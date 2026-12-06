import hashlib
import heapq
import logging
import os
import re
import sqlite3
import threading
import time
from collections import OrderedDict

from documents import DocumentError, extract_chunks
from knowledge_graph import stable_path_id
from models import (CLARIFICATION, REFUSAL, ModelError, pack_vector, verified_response,
                    extract_batch_ids, answer_coverage, _question_fields, FIELD_ALIASES,
                    _field_values, _is_document_value)
from storage import KnowledgeError


LOGGER = logging.getLogger(__name__)
TOP_K = 5

# B2 GraphRAG：图谱 evidence 预算与提示
GRAPH_NO_EVIDENCE = "未找到足以回答该问题的有效图谱关系证据。"
GRAPH_STALE = "来源已失效，请刷新后重试。"
GRAPH_MAX_EVIDENCE = 16          # 单次回答最多使用的图谱关系数
GRAPH_MAX_SOURCES_PER_REL = 4    # 单条关系保留的最大来源数
GRAPH_EXCERPT_LIMIT = 850        # 单条原文截断长度（与 graph_response 一致）
# num_ctx=8192 是 token 上限，不是字符数；预留系统提示词、问题与输出空间。
GRAPH_EVIDENCE_BUDGET = 5600     # GraphRAG 模型-facing evidence 总字符预算
GRAPH_SOURCE_EXCERPT_CAP = 420   # 单条来源摘录在预算内的默认上限
GRAPH_MIN_EXCERPT = 60           # 单条来源至少保留的摘录长度

# B3 HybridRAG：RRF 融合与预算
HYBRID_RRF_K = 60                # RRF 常数（常用默认值）
HYBRID_TOP_K = 8                 # 融合后最终 evidence 数量
HYBRID_EVIDENCE_BUDGET = 6000    # 模型-facing evidence 总字符预算
HYBRID_VECTOR_LIMIT = 8          # 单路向量候选上限（融合前）
HYBRID_GRAPH_LIMIT = 16          # 单路图谱关系上限（融合前）
MIN_SEMANTIC_SCORE = 0.48
MIN_LEXICAL_COVERAGE = 0.38
INDEX_BATCH_SIZE = 12
MAX_INDEX_ATTEMPTS = 3
QUERY_CACHE_SIZE = 128
QUERY_CACHE_TTL = 600

FOLLOW_UP = re.compile(r"^(它|他|其|该|这个|这条|那它|那这个|那[么些个]|上面|还有呢|然后呢)|\b(it|its|that|those|them)\b", re.I)
QUESTION_TERMS = re.compile(r"[\u3400-\u9fff]+|[a-z0-9]+", re.I)
COMMON_TERMS = {"什么", "如何", "怎么", "请问", "哪些", "多少", "是否", "可以", "告诉", "请告", "the", "is", "of", "to", "what", "how"}

# 证据链诊断开关：默认关闭。开启后仅在日志中输出不含原文/密钥/提示词的摘要，
# 不改变检索、绑定、回答或权限行为。
DEBUG_EVIDENCE_ENV = "VECTOR_RAG_DEBUG_EVIDENCE"


def evidence_debug(stage, **fields):
    """按需输出证据链诊断信息；未设置 VECTOR_RAG_DEBUG_EVIDENCE=1 时静默。"""
    if os.environ.get(DEBUG_EVIDENCE_ENV, "0") != "1":
        return
    parts = []
    for key, value in fields.items():
        parts.append(f"{key}={value}")
    LOGGER.warning("[evidence-debug] %s %s", stage, " ".join(parts))


def _batch_graph_evidence(graph, identity, library, role_code, question, batch_ids, start_index=0):
    """复用图谱中该批次的显式关系，为向量批次查询补充可追溯证据（best-effort）。

    只采纳 subjectName 明确包含问题批次的图谱关系；每条关系必须有 sourceIds/sources，
    来源保持 B1 的文档/版本/定位信息。图谱不可用或异常时返回空，不影响向量检索。
    """
    if graph is None or getattr(graph, "repository", None) is None or not batch_ids:
        return [], {}, {"used": False}
    try:
        graph_result = graph.query(identity, library, role_code, question, hops=2) or {}
    except Exception:
        return [], {}, {"used": False, "error": "query_failed"}

    relations = [r for r in (graph_result.get("relations") or [])
                 if isinstance(r, dict) and r.get("sourceIds") and r.get("sources")]
    extra, sources = [], {}
    index = start_index
    matched_batches = set()
    for rel in relations:
        subject = str(rel.get("subjectName") or "")
        rel_batches = [bid for bid in batch_ids if bid in subject]
        if not rel_batches:
            continue
        rel_sources = list(rel.get("sources") or [])
        if not rel_sources:
            continue
        index += 1
        evidence_id = f"S{index}"
        text_parts = [f"{subject} --{rel.get('predicate', '')}--> {rel.get('objectName', '')}"]
        for source_index, source in enumerate(rel_sources[:GRAPH_MAX_SOURCES_PER_REL], 1):
            piece, _truncated = _graph_source_piece(source_index, source, GRAPH_SOURCE_EXCERPT_CAP)
            text_parts.append(piece)
        primary = rel_sources[0]
        extra.append({
            "id": evidence_id,
            "title": f"[图谱批次] {subject} {rel.get('predicate', '')} {rel.get('objectName', '')}",
            "locator": (f"图谱关系 · {primary.get('fileName', '')} v{primary.get('version', '')} "
                        f"{primary.get('location', '')}"),
            "text": "\n".join(text_parts),
            "score": 1.0,
            "batch_ids": rel_batches,
            "sourceType": "graph",
        })
        sources[evidence_id] = {
            "sourceType": "graph",
            "documentId": primary.get("documentId"),
            "fileName": primary.get("fileName"),
            "version": primary.get("version"),
            "location": primary.get("location"),
            "excerpt": primary.get("excerpt"),
            "sources": rel_sources,
            "batchIds": rel_batches,
        }
        matched_batches.update(rel_batches)
    return extra, sources, {
        "used": True,
        "relations": len(extra),
        "matchedBatches": sorted(matched_batches),
    }


def tokens(text):
    terms = set()
    for word in QUESTION_TERMS.findall(text.lower()):
        if re.fullmatch(r"[\u3400-\u9fff]+", word):
            terms.update(word[i:i + 2] for i in range(len(word) - 1))
        else:
            terms.add(word)
    return terms - COMMON_TERMS


def lexical_coverage(terms, row):
    if not terms:
        return 0.0
    return len(terms & tokens(row["file_name"] + "\n" + row["content"])) / len(terms)


def contextualize(question, history):
    prior = next((turn.content.strip() for turn in reversed(history) if turn.role == "user" and turn.content.strip()), "")
    if prior and FOLLOW_UP.search(question):
        return f"前文问题（用于理解指代）：{prior[:240]}\n当前问题：{question}"
    return question


NODE_BATCH_PATTERN = re.compile(r"^B\d{11,16}$")
_BATCH_REFERENCES = re.compile(r"这个批次|该批次|本批次|此批次|这批|该批|此批|上述批次")
_ENTITY_REFERENCES = re.compile(
    r"这个物料|该物料|本物料|此物料|这个节点|该节点|此节点|"
    r"这个对象|该对象|此对象|这个实体|该实体|(?<!其)它")


def _resolve_node_references(question, label, pattern):
    """把问题中的指示代词替换成节点名称，并保证节点名称出现在检索问题里。"""
    resolved = pattern.sub(label, question)
    if label not in resolved:
        resolved = f"{label} {resolved}"
    # 批次编号使用 \b 提取；中文紧邻数字时没有单词边界，需在节点名两侧补空格。
    resolved = re.sub(rf"\s*{re.escape(label)}\s*", f" {label} ", resolved)
    return re.sub(r"\s+", " ", resolved).strip()


def contextualize_graph_node(graph, identity, library, role_code, question,
                             contextualized, node_id):
    """把前端引用的图谱节点解析成可检索的上下文。

    返回 ``(node, resolved_question, start_nodes)``；没有节点引用时原样返回
    ``(None, contextualized, None)``。

    - 只信任服务端按当前身份/资料范围重新解析的 ``node_id``；前端 label/type 仅作展示，
      不参与授权，也不用于赋予证据批次归属。
    - 节点引用优先于历史指代：有节点时直接用当前问题构造检索问题，不把历史问题里的
      其它批次混进来。
    - 批次节点用于消解“这个批次”“该批次”等指代；与问题中显式指定的其它批次冲突时
      返回 409，绝不静默混用。
    - 节点上下文只补充查询对象，证据仍必须来自当前授权范围内的真实召回结果。
    """
    if not node_id:
        return None, contextualized, None
    if graph is None or getattr(graph, "repository", None) is None:
        raise KnowledgeError(503, "知识图谱尚未启用，无法解析引用节点。")
    node = graph.resolve_node(identity, library, role_code, node_id)
    label = str(node.get("label") or "").strip()
    node_type = str(node.get("type") or "").strip()
    if not label:
        raise KnowledgeError(404, "图谱对象不存在或当前账号无权访问。")

    if node_type == "批次" and NODE_BATCH_PATTERN.fullmatch(label):
        explicit = extract_batch_ids(question)
        if explicit and label not in explicit:
            names = "、".join(explicit)
            raise KnowledgeError(
                409,
                f"当前引用节点是批次 {label}，但问题指定了批次 {names}。"
                "请确认要查询的批次，或取消节点引用后重试。")
        resolved = _resolve_node_references(question, label, _BATCH_REFERENCES)
        # 问题同时显式点名多个批次时保留，由逐批次管线处理；否则清掉误混入的其它批次。
        if len(extract_batch_ids(question)) <= 1:
            for other in extract_batch_ids(resolved):
                if other == label:
                    continue
                resolved = re.sub(
                    rf"\s*(?:和|与|及|、)?\s*{re.escape(other)}\s*(?:和|与|及|、)?",
                    " ", resolved)
            resolved = re.sub(r"\s+", " ", resolved).strip()
    else:
        resolved = _resolve_node_references(question, label, _ENTITY_REFERENCES)

    return node, resolved, [node["id"]]


class KnowledgeEngine:
    def __init__(self, store, models):
        self.store = store
        self.models = models
        self.wake = threading.Event()
        self.stopping = threading.Event()
        self.thread = None
        self.query_cache = OrderedDict()
        self.query_cache_lock = threading.Lock()

    def start(self):
        self.thread = threading.Thread(target=self.work, name="knowledge-index", daemon=True)
        self.thread.start()

    def stop(self):
        self.stopping.set()
        self.wake.set()
        if self.thread is not None:
            self.thread.join(timeout=2)

    def enqueue(self):
        self.wake.set()

    def work(self):
        warmup = getattr(self.models, "warmup", None)
        if warmup is not None:
            try:
                warmup()
            except ModelError:
                LOGGER.warning("Model warmup unavailable; normal requests will retry loading models.")
        while not self.stopping.is_set():
            try:
                job = self.store.claim(time.time())
                if job:
                    self.index(job)
                    continue
            except Exception:
                LOGGER.error("Unable to process the knowledge index queue.")
            self.wake.wait(1)
            self.wake.clear()

    def index(self, job):
        try:
            chunks = extract_chunks(job["file_name"], job["original"])
            prepared = []
            for start in range(0, len(chunks), INDEX_BATCH_SIZE):
                if self.stopping.is_set() or not self.store.job_is_current(job):
                    return
                batch = chunks[start:start + INDEX_BATCH_SIZE]
                vectors = self.models.embed([text for _, text in batch])
                prepared.extend((location, text, pack_vector(vector))
                                for (location, text), vector in zip(batch, vectors, strict=True))
            self.store.publish(job, self.models.settings.embedding_model, prepared)
        except DocumentError as cause:
            self.store.fail(job, str(cause))
        except ModelError:
            retry_at = time.time() + 5 * job["attempts"] if job["attempts"] < MAX_INDEX_ATTEMPTS else 0
            self.store.fail(job, "向量模型暂不可用。请确认 Ollama 和向量模型已启动。", retry_at)
        except Exception:
            LOGGER.error("Unable to build a knowledge index.")
            self.store.fail(job, "索引构建失败，请重试。")

    def query_vector(self, identity, query):
        # Only cache the question vector. Permissions and current document versions
        # are queried on every request; no answer or source content is cached here.
        key = (identity.user, self.models.settings.embedding_model, hashlib.sha256(query.encode()).digest())
        with self.query_cache_lock:
            cached = self.query_cache.get(key)
            if cached is not None:
                expires_at, vector = cached
                if time.monotonic() < expires_at:
                    self.query_cache.move_to_end(key)
                    return vector
                del self.query_cache[key]
        embedding, = self.models.embed([query])
        vector = pack_vector(embedding)
        with self.query_cache_lock:
            self.query_cache[key] = (time.monotonic() + QUERY_CACHE_TTL, vector)
            self.query_cache.move_to_end(key)
            while len(self.query_cache) > QUERY_CACHE_SIZE:
                self.query_cache.popitem(last=False)
        return vector

    def search(self, identity, library, query, role_code=None):
        model = self.models.settings.embedding_model
        if not self.store.has_candidates(identity, library, model, role_code):
            return []
        query_vector = self.query_vector(identity, query)
        terms = tokens(query)

        def scored_rows():
            for row in self.store.candidates(identity, library, model, query_vector, role_code):
                similarity = 1 - row["distance"]
                coverage = lexical_coverage(terms, row)
                if similarity >= MIN_SEMANTIC_SCORE or coverage >= MIN_LEXICAL_COVERAGE:
                    score = 0.8 * max(0.0, min(1.0, similarity)) + 0.2 * coverage
                    yield score, row

        return heapq.nlargest(TOP_K, scored_rows(), key=lambda result: result[0])

    def chat(self, identity, library, question, history, role_code=None, retrieval_mode="vector",
             graph=None, retrieval_question=None):
        started = time.perf_counter()
        query = retrieval_question if retrieval_question is not None else contextualize(question, history)
        verify_question = question if retrieval_question is not None else query
        mode = self.models.settings.mode
        insufficient = {"answer": REFUSAL, "status": "insufficient_evidence", "citations": [], "mode": mode,
                        "retrievalMode": retrieval_mode}
        unknown_fields = []
        try:
            search_started = time.perf_counter()
            results = self.search(identity, library, query, role_code)
            search_ms = round((time.perf_counter() - search_started) * 1000, 1)
            question_batch_ids = (extract_batch_ids(query) if retrieval_question is not None
                                  else extract_batch_ids(question))
            mention_lookup = getattr(self.store, "chunks_mentioning", None)
            if len(question_batch_ids) == 1 and callable(mention_lookup):
                # 单批次问题：向量 top-k 可能漏掉目标批次的入库单/状态等 chunk。
                # 按批次编号补全授权 chunks，保证关键字段完整进入证据集。
                seen_chunks = {
                    (row["document_id"], row["version"], row["location"])
                    for _, row in results
                }
                for row in mention_lookup(
                        identity, library, self.models.settings.embedding_model,
                        role_code, question_batch_ids[0]):
                    key = (row["document_id"], row["version"], row["location"])
                    if key not in seen_chunks:
                        seen_chunks.add(key)
                        results.append((0.0, row))
            elif not question_batch_ids and _production_only_question(question):
                # 生产领料问题：补全并限制到领料记录，避免库存/批次资料混入后
                # 模型追加未询问的库存数量、冻结原因等字段。
                if callable(mention_lookup):
                    seen_chunks = {
                        (row["document_id"], row["version"], row["location"])
                        for _, row in results
                    }
                    for keyword in ("生产工单", "领料单"):
                        for row in mention_lookup(
                                identity, library, self.models.settings.embedding_model,
                                role_code, keyword):
                            key = (row["document_id"], row["version"], row["location"])
                            if key not in seen_chunks:
                                seen_chunks.add(key)
                                results.append((0.0, row))
                results = [(score, row) for score, row in results
                           if _production_chunk(row["content"])]
                # 生产领料记录按资料内位置排序，保证 1–30 行先于 31–45 行进入上下文。
                results.sort(key=lambda pair: (pair[1]["document_id"], pair[1]["location"]))
            if not results:
                evidence_debug("search-empty", batches=question_batch_ids, search_ms=search_ms)
                return insufficient
            source_versions = {(row["document_id"], row["version"]) for _, row in results}
            if not self.store.all_still_active(identity, source_versions):
                return insufficient
            rows = {f"S{index}": (score, row) for index, (score, row) in enumerate(results, 1)}

            evidence = []
            evidence_sources = {}
            for source_id, (score, row) in rows.items():
                source_text = row["content"]  # sqlite3.Row 使用键访问，不支持 .get()
                text = source_text
                evidence_batch_ids = [
                    bid for bid in question_batch_ids
                    if text and re.search(r'\b' + re.escape(bid) + r'\b', text)
                ]
                if len(question_batch_ids) == 1:
                    target = question_batch_ids[0]
                    if any(other != target for other in extract_batch_ids(source_text)):
                        focused = _focused_batch_text(source_text, target)
                        if focused:
                            text = focused
                if evidence_batch_ids:
                    batch_label = "[批次 " + "/".join(evidence_batch_ids) + "] "
                elif question_batch_ids:
                    batch_label = "[未标注批次] "
                else:
                    batch_label = ""
                evidence.append({
                    "id": source_id,
                    "title": f"{batch_label}{row['file_name']}",
                    "locator": f"版本 {row['version']} · {row['location']}",
                    "text": text,
                    "score": round(score, 4),
                    "batch_ids": evidence_batch_ids,  # 明确标记该证据支持的批次编号
                })
                evidence_sources[source_id] = {
                    "sourceType": "vector",
                    "documentId": row["document_id"],
                    "fileName": row["file_name"],
                    "version": row["version"],
                    "location": row["location"],
                    "excerpt": source_text,
                    "batchIds": evidence_batch_ids,
                }

            # VectorRAG 只使用向量检索得到的文档证据。graph 参数与 graphContext
            # 仅用于消解查询对象/批次；图谱关系证据不得进入回答上下文或引用列表。
            graph_meta = {"used": False}

            evidence_debug(
                "evidence", batches=question_batch_ids, count=len(evidence),
                search_ms=search_ms, graph=graph_meta,
                items=[{
                    "id": item["id"],
                    "doc": evidence_sources[item["id"]].get("documentId"),
                    "file": evidence_sources[item["id"]].get("fileName"),
                    "version": evidence_sources[item["id"]].get("version"),
                    "location": evidence_sources[item["id"]].get("location"),
                    "batch_ids": item.get("batch_ids"),
                } for item in evidence],
            )

            # 批次查询（单/多）：逐批次独立证据上下文生成并校验，程序合并，避免跨批次串用。
            # 单批次也走此路径，保证与多批次一致的证据裁剪与三态校验语义。
            if question_batch_ids:
                return _chat_multi_batch(
                    self, identity, query, question, question_batch_ids, evidence,
                    evidence_sources, source_versions, mode, retrieval_mode, started)

            answer_started = time.perf_counter()
            answer_query = query
            production_orders = []
            if _production_only_question(question):
                answer_query += ("\n请逐条列出证据中出现的全部生产工单记录，"
                                 "不要只列其中一条；只回答用户询问的领料字段。")
                if not re.search(r"WO\d{6,}", question):
                    evidence_text = "\n".join(item.get("text") or "" for item in evidence)
                    production_orders = sorted(set(re.findall(r"WO\d{6,}", evidence_text)))
                    if production_orders:
                        answer_query += ("\n证据中的工单包括：" + "、".join(production_orders) +
                                         "；必须全部逐条回答，不得遗漏。")
            result = self.models.answer(answer_query, evidence, identity.user)
            answer_ms = round((time.perf_counter() - answer_started) * 1000, 1)
            answer, status, references = verified_response(
                result, set(evidence_sources), question=verify_question, evidence=evidence,
                retry=lambda q, e: self.models.answer(q, e, identity.user))
            if not self.store.all_still_active(identity, source_versions):
                return insufficient
            if status == "answered" and production_orders:
                missing_orders = [order for order in production_orders if order not in answer]
                if missing_orders:
                    retry_question = (answer_query + "\n必须完整包含以下工单：" +
                                      "、".join(missing_orders))
                    second = self.models.answer(retry_question, evidence, identity.user)
                    second_answer, second_status, second_refs = verified_response(
                        second, set(evidence_sources), retry=None)
                    if (second_status != "answered" or
                            any(order not in second_answer for order in production_orders)):
                        return insufficient
                    covered, _missing, second_unknown = answer_coverage(
                        verify_question, second_answer, evidence, second_refs)
                    if not covered:
                        return insufficient
                    answer, status, references = (second_answer, second_status, second_refs)
                    unknown_fields = second_unknown
            if status == "answered":
                _covered, _missing, unknown_fields = answer_coverage(
                    verify_question, answer, evidence, references)
            evidence_debug(
                "answer", status=status, references=references, answer_ms=answer_ms,
                unknown=unknown_fields,
                total_ms=round((time.perf_counter() - started) * 1000, 1),
            )
        except ModelError as cause:
            raise KnowledgeError(503, str(cause)) from cause

        citations = []
        for source_id in references:
            src = evidence_sources.get(source_id)
            if not src:
                continue
            citation = {
                "id": source_id,
                "sourceType": src.get("sourceType") or "vector",
                "documentId": src.get("documentId"),
                "fileName": src.get("fileName"),
                "version": src.get("version"),
                "location": src.get("location"),
                "excerpt": src.get("excerpt"),
                "batchIds": src.get("batchIds") or [],
            }
            if citation["sourceType"] == "graph":
                citation["sources"] = src.get("sources") or []
            citations.append(citation)
        return {"answer": answer, "status": status, "citations": citations, "mode": mode,
                "retrievalMode": retrieval_mode, "unknownFields": unknown_fields}


_CITATION_MARKER = re.compile(r"\[\s*S[1-9][0-9]*\s*\]")

_FACT_LABELS = {"属于物料": "物料", "名称为": "物料名称"}
_PRODUCTION_MARKERS = ("工单", "领料", "发料")
_OTHER_DOMAIN_MARKERS = ("批次", "入库", "质检", "维护", "设备", "MT", "EQ")


def _production_only_question(question):
    text = str(question or "")
    has_production = any(marker in text for marker in _PRODUCTION_MARKERS)
    has_other = any(marker in text for marker in _OTHER_DOMAIN_MARKERS)
    return has_production and not has_other


def _production_chunk(text):
    return any(marker in str(text or "") for marker in
               ("生产工单", "领料单", "领料记录", "发料库位", "PICK"))


def _focused_batch_text(text, target_batch):
    """从包含多个批次的 chunk 中抽出目标批次的字段文本。

    只使用该 chunk 已有的事实抽取结果，不引入外部编号；用于单批次 VectorRAG
    的模型上下文与字段校验，避免相邻批次字段混入。原文仍保留在 citation excerpt。
    """
    from graph_extract import extract_graph

    document = {"id": "focus", "version": 1, "file_name": "focus",
                "library": "personal", "role_code": "", "owner": "focus"}
    projection = extract_graph(document, [{"location": "focus", "content": text}])
    names = {entity["id"]: (entity["type"], entity["name"])
             for entity in projection["entities"]}
    lines = []
    for fact in projection["facts"]:
        subject = names.get(fact["subjectId"])
        obj = names.get(fact["objectId"])
        if not subject or not obj or subject[1] != target_batch:
            continue
        predicate = _FACT_LABELS.get(fact["predicate"], fact["predicate"])
        value = obj[1]
        if value.startswith(fact["predicate"] + " "):
            value = value[len(fact["predicate"]) + 1:]
        lines.append(f"{predicate}：{value}")
    if not lines:
        return None
    return "批次：" + target_batch + "\n" + "\n".join(dict.fromkeys(lines))


def _dedupe_batch_answer(answer):
    """合并同一批次内“内容相同”的重复行，并把它们的引用标记取并集。

    仅作用于单个批次内部（不跨批次），因此不会误删不同批次中相同的字段；
    相同内容来自不同证据时，引用标记会合并保留（如 [S1][S2]）。
    """
    entries, index = [], {}
    for raw in str(answer or "").splitlines():
        line = raw.strip()
        if not line:
            entries.append(("", ""))
            continue
        markers = _CITATION_MARKER.findall(line)
        content = _CITATION_MARKER.sub("", line).strip()
        key = re.sub(r"\s+", " ", content)
        if not key:
            continue
        if key in index:
            pos = index[key]
            current = entries[pos][1]
            for marker in markers:
                if marker not in current:
                    current += marker
            entries[pos] = (key, current)
        else:
            index[key] = len(entries)
            entries.append((key, line))
    result, pending_blank = [], False
    for key, line in entries:
        if key == "":
            pending_blank = True
            continue
        if pending_blank and result:
            result.append("")
        pending_blank = False
        result.append(line)
    return "\n".join(result).strip()


_STRUCTURED_FIELD_ORDER = ("物料", "库位", "在手数量", "可用数量", "冻结数量", "冻结原因",
                           "业务单据", "来源编号", "流水编号", "流水类型", "变更前", "变化", "变更后")


def _order_fields(fields):
    known = [field for field in _STRUCTURED_FIELD_ORDER if field in fields]
    extra = [field for field in fields if field not in _STRUCTURED_FIELD_ORDER]
    return known + extra


def _extract_answer_fields(answer, fields):
    """按已知字段标签从模型回答中抽取值（仅用于结构化业务回答，供统一排版）。"""
    text = str(answer or "")
    positions = []
    for field in fields:
        for alias in sorted(FIELD_ALIASES.get(field) or (field,), key=len, reverse=True):
            index = text.find(alias)
            if index >= 0:
                positions.append((index, field, len(alias)))
                break
    if len(positions) < 2:
        return {}
    positions.sort()
    values = {}
    for i, (index, field, length) in enumerate(positions):
        start = index + length
        match = re.match(r"\s*\**\s*[:：=为是]?\s*\**\s*", text[start:])
        if match:
            start += match.end()
        end = positions[i + 1][0] if i + 1 < len(positions) else len(text)
        for sep in ("\n", "；", ";", "。"):
            pos = text.find(sep, start, end)
            if pos >= 0:
                end = pos
        value = text[start:end].strip(" \t*`~-")
        for _ in range(3):
            value = re.sub(r"[，,；;。\s]+$", "", value)
            value = re.sub(r"(该批次的|该批次|的)$", "", value).strip()
        # 去掉值里误带的批次引用（如 库位：A-02-08，批次 B20260706009）
        value = re.sub(r"[，,]\s*批次\s*B\d{11,16}.*$", "", value).strip()
        # 去掉值尾部的引用说明/来源说明（如“… 以上信息均来自文件”）
        value = re.split(r"\s*以上(?:信息|内容|答案)(?:均|都)?(?:来自|源自|基于)", value)[0]
        values.setdefault(field, value.strip(" \t*`~-，,；;。"))
    return values


def _evidence_has_document(evidence_text):
    """证据原文是否记载了可识别的业务单据（INBOUND_ORDER 等真实单据）。"""
    return any(_is_document_value(value) for value in _field_values(evidence_text, "业务单据"))


_NO_DOCUMENT_VALUE = "资料未提供，无法确认"


def _render_structured_answer(answer, fields, bid, evidence_text=None):
    """把结构化批次业务回答统一渲染为逐字段 Markdown 列表；非结构化返回 None。

    固定顺序、每字段一行；缺失字段保留并标记“无法确认”；保留原有引用标记（末尾）。
    业务单据在证据未提供有效单据时统一显示“资料未提供，无法确认”，避免把解冻描述、
    文件名或记录编号误当成单据。
    """
    values = _extract_answer_fields(answer, fields)
    if not values:
        return None
    if str(answer or "").lstrip().startswith("|"):
        return None  # 表格原文/证据转储，非自然回答，不做字段排版
    has_document = _evidence_has_document(evidence_text) if evidence_text is not None else None
    citations = _CITATION_MARKER.findall(answer)
    lines = [f"**批次 {bid}**"]
    for field in _order_fields(fields):
        value = _CITATION_MARKER.sub("", values.get(field, "")).strip().strip("。")
        if field == "业务单据" and has_document is False:
            value = _NO_DOCUMENT_VALUE
        if not value:
            value = "无法确认"
        lines.append(f"- {field}：{value}")
    if citations:
        lines.append("")
        lines.append(" ".join(dict.fromkeys(citations)))
    return "\n".join(lines)


def _chat_multi_batch(engine, identity, query, question, batch_ids, evidence,
                      evidence_sources, source_versions, mode, retrieval_mode, started):
    """多批次 VectorRAG：逐批次独立证据上下文生成并校验，再由程序合并。

    关键点：每个批次只看到属于该批次的证据（含明确同时支持多批次的共享证据），
    不把全部召回证据塞进同一上下文；模型无法跨批次引用或借字段。合并阶段只拼接
    已校验的各批次回答，不再让模型从混合证据推断关系。
    """
    single = len(batch_ids) == 1
    sections, citations, unknown_fields, statuses = [], [], [], []
    for bid in batch_ids:
        prefix = "" if single else f"【{bid}】\n"
        batch_evidence = [item for item in evidence
                          if bid in (item.get("batch_ids") or [])]
        allowed_ids = {item["id"] for item in batch_evidence}
        batch_query = query
        for other in batch_ids:
            if other != bid:
                # 直接移除其它批次编号及其相邻连接词，避免模型把“其他批次”当实体作答
                batch_query = re.sub(
                    rf"\s*(?:和|与|及|、)?\s*{re.escape(other)}\s*(?:和|与|及|、)?",
                    " ", batch_query)
        batch_query = re.sub(r"\s+", " ", batch_query).strip()
        if single:
            batch_question = (f"只针对批次 {bid} 作答，忽略问题中出现的其它批次编号；"
                              f"证据中如出现其他批次，也必须忽略，不得引用。\n{batch_query}")
            requested = _question_fields(query)
            if requested:
                batch_question += ("\n请逐项回答以下字段：" + "、".join(requested) +
                                   "。每项必须依据证据；确实缺失时才写“无法确认”。")
            if "入库单" in query:
                documents = []
                for item in batch_evidence:
                    for value in _field_values(item.get("text") or "", "业务单据"):
                        if _is_document_value(value) and value not in documents:
                            documents.append(value.strip("，,；;。.：:"))
                if documents:
                    batch_question += ("\n证据中该批次的业务单据有：" +
                                       "、".join(documents) +
                                       "。必须分别列出全部单据，不得合并或省略。")
        else:
            # 多批次：用问题里要求的字段构造“单批次”提问，去掉“分别/两个批次”等会诱发重复的指令
            fields = _question_fields(query)
            if fields:
                batch_question = (f"只查询批次 {bid} 的以下信息：{'、'.join(fields)}。"
                                  f"只回答该批次，不要重复，不要讨论其它批次。")
            else:
                batch_question = f"只针对批次 {bid} 作答，忽略问题中出现的其它批次编号。\n{batch_query}"

        if not batch_evidence:
            sections.append(f"{prefix}当前检索到的资料未提供批次 {bid} 的可核实证据，暂时无法确认。")
            statuses.append("insufficient_evidence")
            unknown_fields.append({"batch": bid, "field": "*"})
            evidence_debug("batch-answer", batch=bid, status="no-evidence")
            continue

        batch_started = time.perf_counter()
        try:
            result = engine.models.answer(batch_question, batch_evidence, identity.user)
            answer, status, references = verified_response(
                result, allowed_ids, question=batch_question, evidence=batch_evidence,
                retry=lambda q, e: engine.models.answer(q, e, identity.user))
        except ModelError as cause:
            raise KnowledgeError(503, str(cause)) from cause
        batch_ms = round((time.perf_counter() - batch_started) * 1000, 1)
        statuses.append(status)
        fields = _question_fields(query) if status == "answered" else []
        evidence_text = "\n".join(str(item.get("text") or "") for item in batch_evidence)
        rendered = (_render_structured_answer(answer, fields, bid, evidence_text)
                    if fields else None)
        if rendered is not None:
            sections.append(rendered)
        else:
            section_answer = answer if single else _dedupe_batch_answer(answer)
            sections.append(f"{prefix}{section_answer}")
        for ref in references:
            src = evidence_sources.get(ref)
            if not src:
                continue
            citation = {
                "id": ref,
                "sourceType": src.get("sourceType") or "vector",
                "documentId": src.get("documentId"),
                "fileName": src.get("fileName"),
                "version": src.get("version"),
                "location": src.get("location"),
                "excerpt": src.get("excerpt"),
                "batchIds": src.get("batchIds") or [],
            }
            if citation["sourceType"] == "graph":
                citation["sources"] = src.get("sources") or []
            citations.append(citation)
        coverage_unknown = []
        if status == "answered":
            coverage = answer_coverage(batch_question, answer, batch_evidence, references)
            coverage_unknown = coverage[2]
            for item in coverage_unknown:
                unknown_fields.append({"batch": bid, **item})
        evidence_debug("batch-answer", batch=bid, status=status, ms=batch_ms,
                       references=references, unknown=coverage_unknown)

    if not engine.store.all_still_active(identity, source_versions):
        return {"answer": REFUSAL, "status": "insufficient_evidence", "citations": [],
                "mode": mode, "retrievalMode": retrieval_mode, "unknownFields": []}

    seen, merged_citations = set(), []
    for citation in citations:
        if citation["id"] in seen:
            continue
        seen.add(citation["id"])
        merged_citations.append(citation)
    final_status = "answered" if any(status == "answered" for status in statuses) else "insufficient_evidence"
    merged = "\n\n".join(sections)
    evidence_debug("answer", status=final_status, batches=batch_ids,
                   total_ms=round((time.perf_counter() - started) * 1000, 1))
    return {"answer": merged, "status": final_status, "citations": merged_citations,
            "mode": mode, "retrievalMode": retrieval_mode, "unknownFields": unknown_fields}


def _graph_insufficient(mode, message=GRAPH_NO_EVIDENCE, status="insufficient_evidence", extra=None):
    """构造 Graph 模式证据不足/拒绝响应；不调用模型、不回退向量。"""
    result = {"answer": REFUSAL, "status": status, "citations": [], "mode": mode,
              "retrievalMode": "graph", "message": message, "graphRefs": {"paths": []}}
    if extra:
        result.update(extra)
    return result


def _normalize_graph_path(path):
    """把 B1 路径（或测试替身路径）标准化为带 pathId 的定位信息。"""
    path = path if isinstance(path, dict) else {}
    relations = [hop for hop in (path.get("relations") or []) if isinstance(hop, dict)]
    node_ids = list(path.get("nodeIds") or path.get("nodes") or [])
    edge_ids = list(path.get("edgeIds") or [])
    fact_ids = list(path.get("factIds") or [])
    if not edge_ids:
        edge_ids = [hop["edgeId"] for hop in relations if hop.get("edgeId")]
    if not fact_ids:
        fact_ids = [hop["factId"] for hop in relations if hop.get("factId")]
    sources = [src for src in (path.get("sources") or []) if isinstance(src, dict)]
    return {
        "pathId": path.get("pathId") or stable_path_id(node_ids, fact_ids, sources),
        "nodeIds": node_ids,
        "edgeIds": list(dict.fromkeys(edge_ids)),
        "factIds": list(dict.fromkeys(fact_ids)),
        "sourceIds": list(path.get("sourceIds") or []),
        "sources": sources,
        "relations": relations,
    }


def _graph_path_index(graph_result):
    """构建 key -> 标准化路径列表，以及 pathId -> 路径。"""
    by_key, by_id = {}, {}
    for raw in (graph_result or {}).get("paths") or []:
        item = _normalize_graph_path(raw)
        by_id[item["pathId"]] = item
        for hop in item["relations"]:
            key = (hop.get("factId"), hop.get("fromNode"), hop.get("toNode"))
            bucket = by_key.setdefault(key, [])
            if item["pathId"] not in {entry["pathId"] for entry in bucket}:
                bucket.append(item)
    return by_key, by_id


def _relation_path_fields(path_refs, key):
    """汇总一条关系在所有关联路径中的 pathId / edgeId / nodeIds。"""
    path_ids, edge_ids, node_ids = [], [], []
    for path in path_refs or []:
        if path["pathId"] not in path_ids:
            path_ids.append(path["pathId"])
        for hop in path["relations"]:
            if (hop.get("factId"), hop.get("fromNode"), hop.get("toNode")) != key:
                continue
            edge_id = hop.get("edgeId") or (
                f"{hop.get('fromNode')}:{hop.get('predicate')}:{hop.get('toNode')}"
                if hop.get("fromNode") and hop.get("predicate") and hop.get("toNode") else None)
            if edge_id and edge_id not in edge_ids:
                edge_ids.append(edge_id)
            for node_id in (hop.get("fromNode"), hop.get("toNode")):
                if node_id and node_id not in node_ids:
                    node_ids.append(node_id)
    return {"pathIds": path_ids, "edgeId": edge_ids[0] if edge_ids else None,
            "nodeIds": node_ids}


def _graph_refs_from_result(graph_result, path_ids=None):
    """按 pathId 筛出可定位的授权路径；来源保持 B1 的完整版本信息。"""
    _, by_id = _graph_path_index(graph_result)
    if path_ids is None:
        selected = list(by_id.values())
    else:
        wanted = set(path_ids)
        selected = [path for pid, path in by_id.items() if pid in wanted]
    return {"paths": [{k: v for k, v in path.items() if k != "relations"} for path in selected]}


def _graph_source_piece(index, source, excerpt_limit):
    """按指定摘录上限生成单条来源文本；截断时加省略号，不伪装成完整原文。"""
    excerpt = str(source.get("excerpt") or "")
    truncated = len(excerpt) > excerpt_limit
    if truncated:
        excerpt = excerpt[:excerpt_limit].rstrip() + "…"
    return (f"[来源{index} {source.get('fileName', '')} v{source.get('version', '')} "
            f"{source.get('location', '')}] {excerpt}"), truncated


def _fit_graph_evidence(spec, allowance):
    """在单条关系预算内分配来源：先保每条关系都有真实来源，再按轮次增加来源。

    返回 (evidence item, 实际纳入的来源列表, 因预算省略的来源数)。
    """
    full_sources = spec["full_sources"]
    candidates = full_sources[:GRAPH_MAX_SOURCES_PER_REL]
    omitted_sources = max(0, len(full_sources) - GRAPH_MAX_SOURCES_PER_REL)
    # 预留标题、结构化关系文本与 locator 开销，剩余额度均分给来源摘录。
    reserve = len(spec["title"]) + len(spec["relation_text"]) + 96
    remaining = max(0, allowance - reserve)
    per_source = max(GRAPH_MIN_EXCERPT, remaining // max(1, len(candidates)))
    per_source = min(per_source, GRAPH_EXCERPT_LIMIT)

    included = list(candidates)

    def build(sources, excerpt_limit, omitted_count):
        pieces = [_graph_source_piece(index, src, excerpt_limit)[0]
                  for index, src in enumerate(sources, 1)]
        text_parts = [spec["relation_text"]] + pieces
        if omitted_count:
            text_parts.append(f"（另有 {omitted_count} 个来源因上下文预算省略）")
        loc_bits = [f"{src.get('fileName', '')} v{src.get('version', '')} {src.get('location', '')}"
                    for src in sources]
        locator = (f"图谱路径{spec['path_index']}·关系{spec['relation_index']} · " + "；".join(loc_bits))
        item = {"id": spec["id"], "title": spec["title"], "locator": locator,
                "text": "\n".join(text_parts), "score": 1.0}
        return item, locator

    item, locator = build(included, per_source, omitted_sources)
    cost = len(item["title"]) + len(locator) + len(item["text"])
    # 预留值只是估算；按实际长度收敛，保证单条不超过分配额度。
    while cost > allowance and len(included) > 1:
        included.pop()
        omitted_sources += 1
        item, locator = build(included, per_source, omitted_sources)
        cost = len(item["title"]) + len(locator) + len(item["text"])
    if cost > allowance and included:
        surplus = cost - allowance
        last = dict(included[-1])
        excerpt = str(last.get("excerpt") or "")
        keep = max(0, len(excerpt) - surplus - 1)
        adjusted = list(included)
        adjusted[-1] = dict(last, excerpt=excerpt[:keep])
        item, locator = build(adjusted, per_source, omitted_sources)
        included = adjusted
    return item, included, omitted_sources


def answer_from_graph(store, models, identity, question, graph_result, contextualized_question=None,
                      verification_question=None):
    """B2：把 B1 的图谱检索结果转换为模型 evidence，生成带关系来源的可追溯回答。

    以关系（hop）为最小 evidence 单位；每次请求独立生成 S-ID 与局部映射，
    不使用全局变量或跨请求缓存。仅使用图谱证据，绝不触发向量检索。
    """
    mode = models.settings.mode
    asked = contextualized_question if contextualized_question is not None else question
    verify = verification_question if verification_question is not None else asked

    # 实体歧义：不静默选择候选
    ambiguous = graph_result.get("ambiguous") or []
    if ambiguous:
        texts = "、".join(str(a.get("text", "")) for a in ambiguous if a.get("text"))
        message = f"{CLARIFICATION} 请确认实体：{texts}。"
        return _graph_insufficient(mode, message, status="needs_clarification",
                                   extra={"ambiguous": ambiguous})

    # 收集有效关系：必须有 sourceIds 且 sources 非空
    relations = graph_result.get("relations") or []
    valid = [r for r in relations
             if isinstance(r, dict) and r.get("sourceIds") and r.get("sources")]
    if not valid:
        return _graph_insufficient(mode)

    # 记录每条关系所属路径序号（pathIndex 保持旧语义）以及全部可定位 pathId
    path_index_by_key = {}
    for path_index, path in enumerate(graph_result.get("paths") or [], 1):
        for hop_item in path.get("relations") or []:
            key = (hop_item.get("factId"), hop_item.get("fromNode"), hop_item.get("toNode"))
            path_index_by_key.setdefault(key, path_index)
    path_refs_by_key, _ = _graph_path_index(graph_result)

    # 先汇总所有关系规格，再在总预算内平均分配，避免前几条关系占满预算。
    specs = []
    for rel_index, rel in enumerate(valid[:GRAPH_MAX_EVIDENCE], 1):
        full_sources = list(rel.get("sources") or [])
        if not full_sources:
            continue
        subject = rel.get("subjectName", "")
        predicate = rel.get("predicate", "")
        obj = rel.get("objectName", "")
        relation_key = (rel.get("factId"), rel.get("fromNode"), rel.get("toNode"))
        path_fields = _relation_path_fields(path_refs_by_key.get(relation_key), relation_key)
        specs.append({
            "id": f"S{rel_index}",
            "full_sources": full_sources,
            "title": f"{subject} {predicate} {obj}",
            "relation_text": f"{subject} --{predicate}--> {obj}",
            "path_index": path_index_by_key.get(relation_key, rel_index),
            "relation_index": rel_index,
            "rel": rel,
            "subject": subject, "predicate": predicate, "obj": obj,
            "relation_key": relation_key, "path_fields": path_fields,
        })

    rows = {}            # S-ID -> 局部映射记录
    evidence = []
    if specs:
        allowance = max(GRAPH_MIN_EXCERPT * 4, GRAPH_EVIDENCE_BUDGET // len(specs) - 24)
    for spec in specs:
        item, included, _omitted = _fit_graph_evidence(spec, allowance)
        evidence.append(item)
        rel = spec["rel"]
        rows[spec["id"]] = {
            "evidenceId": spec["id"],
            "factId": rel.get("factId"),
            "factIds": list(rel.get("factIds") or []),
            "subjectId": rel.get("subjectId"),
            "subjectName": spec["subject"],
            "predicate": spec["predicate"],
            "objectId": rel.get("objectId"),
            "objectName": spec["obj"],
            "sourceIds": list(rel.get("sourceIds") or []),
            # citations 只展示实际进入模型上下文的来源；复检仍用全部来源。
            "sources": included,
            "allSources": spec["full_sources"],
            "pathIndex": spec["path_index"],
            "relationIndex": spec["relation_index"],
            **spec["path_fields"],
        }

    if not rows:
        return _graph_insufficient(mode)

    allowed_ids = set(rows)
    try:
        result = models.answer(asked, evidence, identity.user)
    except ModelError as cause:
        raise KnowledgeError(503, str(cause)) from cause

    answer, status, references = verified_response(
        result, allowed_ids, question=verify, evidence=evidence,
        retry=lambda q, e: models.answer(q, e, identity.user))
    if status == "needs_clarification":
        return _graph_insufficient(mode, CLARIFICATION, status="needs_clarification")
    if status != "answered" or not references:
        return _graph_insufficient(mode)

    # 来源有效性复检：只对本次实际引用的来源做 ACL/版本校验（沿用现有 all_still_active）
    cited_versions = set()
    for ref in references:
        # 复检覆盖该关系的全部来源（包括因预算未进入模型的来源），不放宽要求。
        for src in rows[ref].get("allSources", rows[ref]["sources"]):
            if src.get("documentId") and src.get("version") is not None:
                cited_versions.add((src["documentId"], src["version"]))
    if cited_versions and not store.all_still_active(identity, cited_versions):
        return _graph_insufficient(mode, GRAPH_STALE)

    # 构造 citations：一条 citation 对应一条关系，内部保留完整 sources 数组
    citations = []
    for ref in references:
        row = rows[ref]
        sources = row["sources"]
        primary = sources[0]
        citations.append({
            # 前端兼容字段
            "id": ref,
            "sourceType": "graph",
            "documentId": primary.get("documentId"),
            "fileName": primary.get("fileName"),
            "version": primary.get("version"),
            "location": primary.get("location"),
            "excerpt": primary.get("excerpt"),
            # 图谱字段
            "factId": row["factId"],
            "factIds": row["factIds"],
            "subjectId": row["subjectId"],
            "subjectName": row["subjectName"],
            "predicate": row["predicate"],
            "objectId": row["objectId"],
            "objectName": row["objectName"],
            "sourceIds": row["sourceIds"],
            "sources": sources,
            "pathIndex": row["pathIndex"],
            "relationIndex": row["relationIndex"],
            "pathIds": row["pathIds"],
            "edgeId": row["edgeId"],
            "nodeIds": row["nodeIds"],
        })

    # 同一来源（同一 documentId/version/chunk）只保留一个展示项；
    # 不同 chunk、不同文档仍分别保留。合并时把被折叠的关系放入 relatedRelations，
    # graphRefs 仍保留全部路径与关系，不丢失可追溯信息。
    def _dedupe_graph_citations(items):
        grouped, order, id_map = {}, [], {}
        for citation in items:
            primary = (citation.get("sources") or [{}])[0]
            key = (citation.get("documentId"), citation.get("version"),
                   primary.get("id") or citation.get("id"))
            relation = {
                "factId": citation.get("factId"),
                "subjectName": citation.get("subjectName"),
                "predicate": citation.get("predicate"),
                "objectName": citation.get("objectName"),
                "pathIds": list(citation.get("pathIds") or []),
            }
            if key not in grouped:
                kept = dict(citation)
                kept["relatedRelations"] = [relation]
                grouped[key] = kept
                order.append(key)
                id_map[citation["id"]] = citation["id"]
                continue
            kept = grouped[key]
            id_map[citation["id"]] = kept["id"]
            for field in ("pathIds", "factIds", "sourceIds"):
                merged = list(dict.fromkeys((kept.get(field) or [])
                                            + (citation.get(field) or [])))
                kept[field] = merged
            source_map = {source.get("id"): source for source in (kept.get("sources") or [])}
            for source in citation.get("sources") or []:
                source_map.setdefault(source.get("id"), source)
            kept["sources"] = list(source_map.values())
            kept["relatedRelations"].append(relation)
        return [grouped[key] for key in order], id_map

    citations, citation_id_map = _dedupe_graph_citations(citations)

    cited_path_ids = []
    for ref in references:
        for path_id in rows[ref]["pathIds"]:
            if path_id not in cited_path_ids:
                cited_path_ids.append(path_id)
    graph_refs = _graph_refs_from_result(graph_result, cited_path_ids)

    # B6: GraphRAG 批次编号一致性校验
    import re as _re
    # 从答案文本中提取批次编号
    answer_batch_nums = _re.findall(r'\bB\d{11,16}\b', answer)
    # 从图谱证据中提取批次编号（ relations 中的 subjectName ）
    evidence_batch_nums = set()
    for rel in (graph_result.get("relations") or []):
        if isinstance(rel, dict):
            sn = rel.get("subjectName", "")
            for m in _re.findall(r'\bB\d{11,16}\b', sn):
                evidence_batch_nums.add(m)
    # 校验规则：
    # - 如果证据中只有唯一的明确批次编号，且答案中的不一致，用证据编号纠正
    # - 如果证据有多个不同编号、证据不足或无法唯一确定，不得猜测、截断或替换
    # - 不得硬编码具体编号，仅基于当前证据集进行一致性校验
    if len(evidence_batch_nums) == 1:
        # 唯一证据编号
        unique_evidence_num = evidence_batch_nums.pop()
        if answer_batch_nums and answer_batch_nums[0] != unique_evidence_num:
            # 模型输出与证据不一致，用证据编号纠正答案中的批次编号
            # 先移除答案中原有的批次编号，再插入正确的编号
            answer = _re.sub(r'\bB\d{11,16}\b', unique_evidence_num, answer, count=1)
    # 如果 evidence_batch_nums 是空集或有多个，完全不做任何修改，保持原样
    # 如果 answer_batch_nums 为空，也保持原样（无答案中的批次编号）

    # 保留正文引用标记，并把 [S1, S2, ...] 展开为 [S1] [S2]...
    # 同一来源的多个引用统一映射到去重后实际存在的 citation ID，
    # 保证前端每个 [Sx] 都能打开对应来源卡片。
    citation_list = re.compile(
        r"\[\s*(S[1-9][0-9]*(?:\s*[,;，、]\s*S[1-9][0-9]*)*)\s*\]")

    def _normalize_markers(match):
        ids = re.findall(r"S[1-9][0-9]*", match.group(1))
        mapped = [citation_id_map.get(item, item) for item in ids]
        return " ".join(f"[{item}]" for item in dict.fromkeys(mapped))

    answer = citation_list.sub(_normalize_markers, answer)
    # 折叠连续重复的同一引用，避免 [S1] [S1] [S1] 这类噪声。
    answer = re.sub(r"(\[S[1-9][0-9]*\])(?:\s*\1)+", r"\1", answer).strip()
    if not answer:
        answer = REFUSAL

    return {
        "answer": answer,
        "status": status,
        "citations": citations,
        "mode": mode,
        "retrievalMode": "graph",
        "graphRefs": graph_refs,
        "graphPaths": graph_result.get("paths") or [],
        "graphRelations": graph_result.get("relations") or [],
    }


# ---------------------------------------------------------------------------
# B3：HybridRAG —— 统一 evidence、RRF 融合、双路检索与回答
# ---------------------------------------------------------------------------

def _blank_evidence_record(source_type, rank):
    """构造统一内部 evidence 记录骨架（不要求所有字段填值）。"""
    return {
        "id": None, "sourceType": source_type, "rank": rank,
        "documentId": None, "fileName": None, "version": None, "location": None,
        "excerpt": None, "score": None, "chunkId": None,
        "factId": None, "factIds": [], "subjectId": None, "subjectName": None,
        "predicate": None, "objectId": None, "objectName": None,
        "sourceIds": [], "sources": [], "pathIndex": None, "relationIndex": None,
        "pathIds": [], "edgeId": None, "nodeIds": [],
        "dedupKey": None, "rrfScore": 0.0,
    }


def _merge_sources(existing, new):
    """按 source id 合并来源列表，保持顺序、去重。"""
    seen = {s.get("id") for s in existing}
    for src in new:
        if src.get("id") not in seen:
            existing.append(src)
            seen.add(src.get("id"))


def _row_value(row, key, default=None):
    """兼容 sqlite3.Row、dict 及其他映射的字段读取。

    KnowledgeStore 使用 sqlite3.Row，而部分调用方/测试直接传 dict。
    sqlite3.Row 不支持 .get()，必须用键访问；缺失字段仍返回默认值。
    """
    if isinstance(row, sqlite3.Row):
        return row[key] if key in row.keys() else default
    getter = getattr(row, "get", None)
    if callable(getter):
        return getter(key, default)
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return default


def vector_records_from_search(results, limit=HYBRID_VECTOR_LIMIT):
    """把 search() 的 (score, row) 结果标准化为统一内部记录。

    Vector 无真实 chunkId，使用代理键 (document_id, version, location, content) 去重。
    score 为真实检索分数，不伪造 Fact/chunkId。
    """
    records, seen = [], set()
    rank = 0
    for score, row in (results or [])[:limit]:
        document_id = _row_value(row, "document_id")
        version = _row_value(row, "version")
        location = _row_value(row, "location")
        content = _row_value(row, "content")
        proxy = (document_id, version, location, content)
        if proxy in seen:
            continue
        seen.add(proxy)
        rank += 1
        rec = _blank_evidence_record("vector", rank)
        rec.update({
            "documentId": document_id, "fileName": _row_value(row, "file_name"),
            "version": version, "location": location,
            "excerpt": content, "score": score,
            "dedupKey": proxy,
        })
        records.append(rec)
    return records


def graph_records_from_query(graph_result, limit=HYBRID_GRAPH_LIMIT):
    """把 B1 query() 的关系结果标准化为统一内部记录。

    以 (subjectId, predicate, objectId) 为逻辑关系身份去重并合并来源；
    graph 不伪造向量 score（score 保持 None）。仅使用已通过 B1 授权的结果。
    """
    records, by_key = [], {}
    path_index_by_key = {}
    for path_index, path in enumerate((graph_result or {}).get("paths") or [], 1):
        for hop_item in path.get("relations") or []:
            key = (hop_item.get("factId"), hop_item.get("fromNode"), hop_item.get("toNode"))
            path_index_by_key.setdefault(key, path_index)
    path_refs_by_key, _ = _graph_path_index(graph_result)

    relations = (graph_result or {}).get("relations") or []
    for rel in relations:
        if not isinstance(rel, dict) or not rel.get("sourceIds") or not rel.get("sources"):
            continue
        logical_key = (rel.get("subjectId"), rel.get("predicate"), rel.get("objectId"))
        relation_key = (rel.get("factId"), rel.get("fromNode"), rel.get("toNode"))
        path_fields = _relation_path_fields(path_refs_by_key.get(relation_key), relation_key)
        if logical_key in by_key:
            rec = by_key[logical_key]
            for fact_id in (rel.get("factIds") or []):
                if fact_id not in rec["factIds"]:
                    rec["factIds"].append(fact_id)
            for sid in (rel.get("sourceIds") or []):
                if sid not in rec["sourceIds"]:
                    rec["sourceIds"].append(sid)
            _merge_sources(rec["sources"], rel.get("sources") or [])
            for path_id in path_fields["pathIds"]:
                if path_id not in rec["pathIds"]:
                    rec["pathIds"].append(path_id)
            if not rec["edgeId"] and path_fields["edgeId"]:
                rec["edgeId"] = path_fields["edgeId"]
            for node_id in path_fields["nodeIds"]:
                if node_id not in rec["nodeIds"]:
                    rec["nodeIds"].append(node_id)
            continue
        if len(records) >= limit:
            continue
        rec = _blank_evidence_record("graph", len(records) + 1)
        rec.update({
            "factId": rel.get("factId"), "factIds": list(rel.get("factIds") or []),
            "subjectId": rel.get("subjectId"), "subjectName": rel.get("subjectName"),
            "predicate": rel.get("predicate"),
            "objectId": rel.get("objectId"), "objectName": rel.get("objectName"),
            "sourceIds": list(rel.get("sourceIds") or []),
            "sources": list(rel.get("sources") or []),
            "pathIndex": path_index_by_key.get(relation_key, None),
            "relationIndex": len(records) + 1,
            "dedupKey": logical_key,
            **path_fields,
        })
        by_key[logical_key] = rec
        records.append(rec)
    # rank 按最终顺序重新编号
    for i, rec in enumerate(records, 1):
        rec["rank"] = i
    return records


def rrf_fuse(vector_records, graph_records, k=HYBRID_RRF_K):
    """对两路统一记录做 Reciprocal Rank Fusion：RRF(d)=Σ 1/(k+rank)。

    去重键含 sourceType，Vector Chunk 与 Graph Relation 永不合并。
    返回按 RRF 得分降序排列的记录（rrfScore 内嵌于记录，仅供内部排序）。
    """
    fused = {}
    for rec in list(vector_records or []) + list(graph_records or []):
        key = (rec["sourceType"], rec["dedupKey"])
        if key not in fused:
            fused[key] = rec
        fused[key]["rrfScore"] += 1.0 / (k + rec["rank"])
    ordered = sorted(fused.values(),
                     key=lambda r: (-r["rrfScore"], r["sourceType"], r["rank"]))
    return ordered


def _hybrid_graph_evidence(rec, source_limit, excerpt_limit):
    """在给定来源数与摘录上限下构造 Graph evidence，返回实际纳入的来源。"""
    subject = rec.get("subjectName") or ""
    predicate = rec.get("predicate") or ""
    obj = rec.get("objectName") or ""
    title = f"[图谱关系] {subject} {predicate} {obj}"
    sources = rec.get("sources") or []
    selected = sources[:source_limit]
    omitted_sources = max(0, len(sources) - source_limit)
    loc_bits = [f"{s.get('fileName','')} v{s.get('version','')} {s.get('location','')}"
                for s in selected]
    locator = "图谱关系 · " + "；".join(loc_bits)
    text_parts = [f"{subject} --{predicate}--> {obj}"]
    for index, src in enumerate(selected, 1):
        piece, _truncated = _graph_source_piece(index, src, excerpt_limit)
        text_parts.append(piece)
    if omitted_sources:
        text_parts.append(f"（另有 {omitted_sources} 个来源因上下文预算省略）")
    return {"title": title, "locator": locator, "text": "\n".join(text_parts)}, selected


def _record_batch_ids(rec, batch_ids):
    """记录自身明确归属的批次；不根据语义相似度推断。

    - 向量记录：批次编号必须出现在摘录原文中；
    - 图谱记录：批次编号必须出现在关系主体 subjectName 中（避免共享指标值
      节点把其它批次带进来）。
    """
    if not batch_ids:
        return []
    source = (str(rec.get("subjectName") or "")
              if rec.get("sourceType") == "graph" else str(rec.get("excerpt") or ""))
    # 不用 \b：中文字符也属于 Unicode \w，会吞掉“批次B...”这种无空格边界。
    return [bid for bid in batch_ids
            if re.search(r"(?<![A-Za-z0-9])" + re.escape(bid) + r"(?![A-Za-z0-9])",
                         source)]


def _hybrid_model_evidence(records, budget=HYBRID_EVIDENCE_BUDGET, batch_ids=None,
                           start_index=0):
    """把融合后的统一记录转成模型-facing evidence 与 S-ID 映射。

    - Vector 保留真实 score；Graph 不伪造 score。
    - Graph 单条记录过大时按档位压缩来源摘录/来源数，而不是整条跳过；
      档位用尽仍超预算才省略该条。
    - rows 中只登记实际进入模型的来源，保证引用映射与上下文一致。
    - batch_ids 非 None 时用于逐批次上下文：只保留明确归属批次的记录，为每条
      evidence 写入 batch_ids 与批次标题；默认 None 保持原有混合行为不变。
    """
    annotated = batch_ids is not None
    evidence, rows = [], {}
    omitted = 0
    used = 0
    hybrid_configs = (
        (GRAPH_MAX_SOURCES_PER_REL, GRAPH_SOURCE_EXCERPT_CAP),
        (3, 180), (2, 120), (1, GRAPH_MIN_EXCERPT),
    )
    for offset, rec in enumerate(records, 1):
        idx = start_index + offset
        record_batches = _record_batch_ids(rec, batch_ids) if annotated else []
        if annotated and not record_batches:
            omitted += 1
            continue
        label = "/".join(record_batches)
        source_type = rec["sourceType"]
        if source_type == "vector":
            title = f"[文档片段] {rec.get('fileName') or ''}"
            if annotated:
                title = f"[批次 {label}] {rec.get('fileName') or ''}"
            locator = f"版本 {rec.get('version')} · {rec.get('location')}"
            excerpt = str(rec.get("excerpt") or "")
            if len(excerpt) > GRAPH_EXCERPT_LIMIT:
                excerpt = excerpt[:GRAPH_EXCERPT_LIMIT].rstrip() + "…"
            item = {"id": f"S{idx}", "title": title, "locator": locator, "text": excerpt,
                    "score": round(rec["score"], 4) if rec.get("score") is not None else 0.0}
            if annotated:
                item["batch_ids"] = record_batches
            cost = len(title) + len(locator) + len(excerpt)
            if used + cost > budget:
                omitted += 1
                continue
            used += cost
            evidence.append(item)
            row_record = rec
            if annotated:
                row_record = dict(rec, batchIds=record_batches)
            rows[item["id"]] = {"record": row_record, "evidenceId": item["id"]}
            continue

        # Graph：逐档压缩，优先保留关系主体与来源身份。
        chosen = None
        for source_limit, excerpt_limit in hybrid_configs:
            candidate, selected = _hybrid_graph_evidence(rec, source_limit, excerpt_limit)
            if annotated:
                candidate = dict(candidate, title=f"[批次 {label}] {candidate['title']}")
            cost = len(candidate["title"]) + len(candidate["locator"]) + len(candidate["text"])
            if used + cost <= budget:
                chosen = (candidate, selected, cost)
                break
        if chosen is None:
            omitted += 1
            continue
        candidate, selected, cost = chosen
        item = {"id": f"S{idx}", "title": candidate["title"],
                "locator": candidate["locator"], "text": candidate["text"]}
        if annotated:
            item["batch_ids"] = record_batches
        used += cost
        evidence.append(item)
        row_record = dict(rec)
        row_record["sources"] = selected  # 引用只含实际进入模型的来源
        row_record["allSources"] = rec.get("sources") or []  # 复检仍用全部来源
        if annotated:
            row_record["batchIds"] = record_batches
        rows[item["id"]] = {"record": row_record, "evidenceId": item["id"]}
    return evidence, rows, omitted


def _hybrid_citation(source_id, record):
    """按记录类型构造 citation：前端兼容字段 + sourceType + 各自特有字段。"""
    if record["sourceType"] == "vector":
        return {
            "id": source_id, "sourceType": "vector",
            "documentId": record.get("documentId"), "fileName": record.get("fileName"),
            "version": record.get("version"), "location": record.get("location"),
            "excerpt": record.get("excerpt"),
        }
    sources = record.get("sources") or []
    primary = sources[0] if sources else {}
    return {
        "id": source_id, "sourceType": "graph",
        "documentId": primary.get("documentId"), "fileName": primary.get("fileName"),
        "version": primary.get("version"), "location": primary.get("location"),
        "excerpt": primary.get("excerpt"),
        "factId": record.get("factId"), "factIds": record.get("factIds"),
        "subjectId": record.get("subjectId"), "subjectName": record.get("subjectName"),
        "predicate": record.get("predicate"),
        "objectId": record.get("objectId"), "objectName": record.get("objectName"),
        "sourceIds": record.get("sourceIds"), "sources": sources,
        "pathIndex": record.get("pathIndex"), "relationIndex": record.get("relationIndex"),
        "pathIds": record.get("pathIds") or [], "edgeId": record.get("edgeId"),
        "nodeIds": record.get("nodeIds") or [],
    }


def _chat_hybrid_multi_batch(store, engine, identity, question, batch_ids, fused,
                             graph_result, details, retrieval_status, mode, started):
    """Hybrid 多批次：逐批次独立证据、独立模型调用与校验，最后由程序合并。

    与 VectorRAG 的 _chat_multi_batch 语义一致，但证据来自 Hybrid 的 RRF 融合结果：
    - 只保留明确归属问题批次的向量/图谱记录；图谱记录按 subjectName 过滤，
      避免共享指标值节点把其它批次带入（如 B20260708012）；
    - 每条 evidence 写入 batch_ids 与批次标题，满足系统提示的批次标注要求；
    - 每个批次只看本批次证据，回答中不得出现其它问题批次；
    - 图谱不可用时仍可只用向量证据完成逐批次回答。
    """
    kept = [rec for rec in fused if _record_batch_ids(rec, batch_ids)]
    source_versions = set()
    for rec in kept:
        if rec["sourceType"] == "vector":
            if rec.get("documentId") and rec.get("version") is not None:
                source_versions.add((rec["documentId"], rec["version"]))
        else:
            for src in rec.get("sources") or []:
                if src.get("documentId") and src.get("version") is not None:
                    source_versions.add((src["documentId"], src["version"]))

    fields = _question_fields(question)
    sections, citations, unknown_fields, statuses = [], [], [], []
    all_rows, cited_path_ids = {}, []
    next_index = 0
    omitted_total = 0

    for bid in batch_ids:
        prefix = f"【{bid}】\n"
        batch_query = question
        for other in batch_ids:
            if other != bid:
                batch_query = re.sub(
                    rf"\s*(?:和|与|及|、)?\s*{re.escape(other)}\s*(?:和|与|及|、)?",
                    " ", batch_query)
        batch_query = re.sub(r"\s+", " ", batch_query).strip()
        if fields:
            batch_question = (f"只查询批次 {bid} 的以下信息：{'、'.join(fields)}。"
                              f"只回答该批次，不要重复，不要讨论其它批次。")
        else:
            batch_question = (f"只针对批次 {bid} 作答，忽略问题中出现的其它批次编号。\n"
                              f"{batch_query}")

        batch_records = [rec for rec in kept if bid in _record_batch_ids(rec, [bid])]
        if not batch_records:
            sections.append(f"{prefix}当前检索到的资料未提供批次 {bid} 的可核实证据，暂时无法确认。")
            statuses.append("insufficient_evidence")
            unknown_fields.append({"batch": bid, "field": "*"})
            evidence_debug("batch-answer", batch=bid, status="no-evidence")
            continue

        batch_evidence, rows, omitted = _hybrid_model_evidence(
            batch_records, batch_ids=[bid], start_index=next_index)
        omitted_total += omitted
        next_index += len(batch_evidence)
        all_rows.update(rows)
        if not batch_evidence:
            sections.append(f"{prefix}当前检索到的资料未提供批次 {bid} 的可核实证据，暂时无法确认。")
            statuses.append("insufficient_evidence")
            unknown_fields.append({"batch": bid, "field": "*"})
            evidence_debug("batch-answer", batch=bid, status="no-evidence")
            continue

        try:
            result = engine.models.answer(batch_question, batch_evidence, identity.user)
            answer, status, references = verified_response(
                result, set(rows), question=batch_question, evidence=batch_evidence,
                retry=lambda q, e: engine.models.answer(q, e, identity.user))
            answer = _strip_source_tail(answer)
        except ModelError as cause:
            raise KnowledgeError(503, str(cause)) from cause

        # 逐批次隔离：本批次回答不得引入问题中的其它批次。
        leaked = [other for other in batch_ids if other != bid and other in answer]
        if leaked:
            status = "insufficient_evidence"
            answer = REFUSAL
            references = []

        statuses.append(status)
        if status == "answered":
            coverage = answer_coverage(batch_question, answer, batch_evidence, references)
            for item in coverage[2]:
                unknown_fields.append({"batch": bid, **item})
        evidence_text = "\n".join(str(item.get("text") or "") for item in batch_evidence)
        rendered = (_render_structured_answer(answer, fields, bid, evidence_text)
                    if fields and status == "answered" else None)
        if rendered is not None:
            sections.append(rendered)
        else:
            sections.append(f"{prefix}{_dedupe_batch_answer(answer)}")

        if status != "answered":
            continue
        for ref in references:
            row = all_rows.get(ref)
            if not row:
                continue
            citation = _hybrid_citation(ref, row["record"])
            citation["batchIds"] = row["record"].get("batchIds") or []
            citations.append(citation)
            rec = row["record"]
            if rec["sourceType"] == "graph":
                for path_id in rec.get("pathIds") or []:
                    if path_id not in cited_path_ids:
                        cited_path_ids.append(path_id)
        evidence_debug("batch-answer", batch=bid, status=status, references=references)

    if source_versions and not store.all_still_active(identity, source_versions):
        return _hybrid_response("insufficient_evidence", mode, GRAPH_STALE, details=details,
                                retrieval_status=retrieval_status)

    seen, merged_citations = set(), []
    for citation in citations:
        if citation["id"] in seen:
            continue
        seen.add(citation["id"])
        merged_citations.append(citation)
    final_status = ("answered" if any(status == "answered" for status in statuses)
                    else "insufficient_evidence")
    message = (f"（因上下文预算省略 {omitted_total} 条证据来源展示）"
               if omitted_total else "")
    graph_refs = _graph_refs_from_result(graph_result, cited_path_ids)
    evidence_debug("answer", status=final_status, batches=batch_ids,
                   total_ms=round((time.perf_counter() - started) * 1000, 1))
    return {"answer": "\n\n".join(sections), "status": final_status,
            "citations": merged_citations, "mode": mode, "retrievalMode": "hybrid",
            "retrievalStatus": retrieval_status, "retrievalDetails": details,
            "message": message, "graphRefs": graph_refs,
            "unknownFields": unknown_fields}


_SOURCE_TAIL = re.compile(
    r"\s*(?:[\[【(（]\s*)?(?:原文来自|原文来源|资料来源|来源)\s*[:：]\s*"
    r"(S[1-9][0-9]*(?:\s*[,，、;；]?\s*S[1-9][0-9]*)*)"
    r"\s*(?:[\]】)）])?\s*[。.]?\s*$"
)


def _strip_source_tail(answer):
    """移除模型在正文末尾自行拼接的「[原文来自：S2, S3]」来源尾注。

    只处理带“原文来自/原文来源/资料来源/来源”前缀的尾注；普通行内 [S2] 引用
    和真实答案内容保持不变。若整段只有该尾注，则保留原文，避免产生空回答。
    """
    text = str(answer or "")
    stripped = _SOURCE_TAIL.sub("", text).rstrip()
    return stripped if stripped else text


def _hybrid_response(status, mode, message="", citations=None, details=None, extra=None,
                     retrieval_status=None, graph_refs=None):
    # retrievalStatus 描述两路检索健康度（complete/partial/unavailable），
    # 与回答 status（answered/insufficient_evidence/...）相互独立。
    result = {"answer": REFUSAL, "status": status, "citations": citations or [],
              "mode": mode, "retrievalMode": "hybrid",
              "retrievalStatus": retrieval_status if retrieval_status is not None else "complete",
              "retrievalDetails": details or {}, "message": message,
              "graphRefs": graph_refs or {"paths": []}}
    if extra:
        result.update(extra)
    return result


def answer_from_hybrid(store, engine, graph, identity, library, role_code,
                       question, contextualized_question=None, start_nodes=None,
                       verification_question=None):
    """B3：Hybrid 双路检索 → RRF 融合 → 统一 evidence → 模型回答与引用验证。

    两路独立执行、异常隔离；不修改 Vector/Graph 单独模式。
    """
    mode = engine.models.settings.mode
    asked = contextualized_question if contextualized_question is not None else question
    verify = verification_question if verification_question is not None else asked
    started = time.perf_counter()

    # ---- 两路独立执行，异常隔离 ----
    vector_results, vector_detail = [], {"status": "no_evidence"}
    try:
        vector_results = engine.search(identity, library, asked, role_code) or []
        vector_detail = {"status": "success" if vector_results else "no_evidence",
                         "count": len(vector_results)}
    except (KnowledgeError, ModelError):
        vector_detail = {"status": "unavailable"}

    graph_result, graph_detail = {}, {"status": "no_evidence"}
    if graph is None or graph.repository is None:
        graph_detail = {"status": "unavailable"}
    else:
        try:
            query_kwargs = {"hops": 2}
            if start_nodes:
                query_kwargs["start_nodes"] = start_nodes
            graph_result = graph.query(identity, library, role_code, asked, **query_kwargs) or {}
            graph_relations = [r for r in (graph_result.get("relations") or [])
                               if isinstance(r, dict) and r.get("sourceIds") and r.get("sources")]
            graph_detail = {"status": "success" if graph_relations else "no_evidence",
                            "count": len(graph_relations)}
        except KnowledgeError:
            graph_detail = {"status": "unavailable"}

    details = {"vector": vector_detail, "graph": graph_detail}
    vector_unavailable = vector_detail["status"] == "unavailable"
    graph_unavailable = graph_detail["status"] == "unavailable"
    retrieval_status = ("unavailable" if vector_unavailable and graph_unavailable
                        else "partial" if vector_unavailable or graph_unavailable
                        else "complete")

    if retrieval_status == "unavailable":
        return _hybrid_response("unavailable", mode, "向量与图谱检索均不可用。",
                                details=details, retrieval_status="unavailable")

    # 实体歧义：不静默选择
    if not graph_unavailable and (graph_result.get("ambiguous") or []):
        texts = "、".join(str(a.get("text", "")) for a in graph_result["ambiguous"] if a.get("text"))
        return _hybrid_response("needs_clarification", mode,
                                f"{CLARIFICATION} 请确认实体：{texts}。",
                                details=details, extra={"ambiguous": graph_result["ambiguous"]},
                                retrieval_status=retrieval_status)

    vector_records = vector_records_from_search(vector_results)
    graph_records = graph_records_from_query(graph_result)
    batch_ids = extract_batch_ids(asked)
    if len(batch_ids) >= 2:
        # 逐批次 Hybrid：先剔除与问题批次无关的记录，避免无关图谱关系挤占预算。
        vector_records = [rec for rec in vector_records if _record_batch_ids(rec, batch_ids)]
        graph_records = [rec for rec in graph_records if _record_batch_ids(rec, batch_ids)]
    elif len(batch_ids) == 1:
        # 单批次 Hybrid：向量 chunk 若同时包含其他批次，整条不进入模型上下文，
        # 避免同一表格/同一 PDF 中的相邻批次被当成目标批次关系。
        target = batch_ids[0]

        def mentions_other_batch(rec):
            text = (str(rec.get("subjectName") or "")
                    if rec.get("sourceType") == "graph" else str(rec.get("excerpt") or ""))
            return any(item != target for item in extract_batch_ids(text))

        vector_records = [rec for rec in vector_records if not mentions_other_batch(rec)]
        graph_records = [rec for rec in graph_records if not mentions_other_batch(rec)]
        if vector_detail.get("status") != "unavailable":
            vector_detail.update(status="success" if vector_records else "no_evidence",
                                 count=len(vector_records))
        if graph_detail.get("status") != "unavailable":
            graph_detail.update(status="success" if graph_records else "no_evidence",
                                count=len(graph_records))
    fused = rrf_fuse(vector_records, graph_records)[:HYBRID_TOP_K]
    if not fused:
        return _hybrid_response("insufficient_evidence", mode,
                                "未找到足以回答该问题的有效证据。", details=details,
                                retrieval_status=retrieval_status)

    if len(batch_ids) >= 2:
        return _chat_hybrid_multi_batch(store, engine, identity, asked, batch_ids, fused,
                                        graph_result, details, retrieval_status, mode,
                                        started)

    evidence, rows, omitted = _hybrid_model_evidence(fused)
    if not evidence:
        return _hybrid_response("insufficient_evidence", mode,
                                "未找到足以回答该问题的有效证据。", details=details,
                                retrieval_status=retrieval_status)
    message = f"（因上下文预算省略 {omitted} 条证据来源展示）" if omitted else ""

    try:
        result = engine.models.answer(asked, evidence, identity.user)
    except ModelError as cause:
        raise KnowledgeError(503, str(cause)) from cause

    answer, status, references = verified_response(
        result, set(rows), question=verify, evidence=evidence,
        retry=lambda q, e: engine.models.answer(q, e, identity.user))
    answer = _strip_source_tail(answer)
    if status == "needs_clarification":
        return _hybrid_response("needs_clarification", mode, CLARIFICATION, details=details,
                                retrieval_status=retrieval_status)
    if status != "answered" or not references:
        return _hybrid_response("insufficient_evidence", mode, message, details=details,
                                retrieval_status=retrieval_status)

    # 回答后来源有效性复检（合并两路真实引用来源，去重，一次校验）
    cited_versions = set()
    for ref in references:
        rec = rows[ref]["record"]
        if rec["sourceType"] == "vector":
            if rec.get("documentId") and rec.get("version") is not None:
                cited_versions.add((rec["documentId"], rec["version"]))
        else:
            for src in (rec.get("allSources") or rec.get("sources") or []):
                if src.get("documentId") and src.get("version") is not None:
                    cited_versions.add((src["documentId"], src["version"]))
    if cited_versions and not store.all_still_active(identity, cited_versions):
        return _hybrid_response("insufficient_evidence", mode, GRAPH_STALE, details=details,
                                retrieval_status=retrieval_status)

    citations = [_hybrid_citation(ref, rows[ref]["record"]) for ref in references]
    cited_path_ids = []
    for ref in references:
        rec = rows[ref]["record"]
        if rec["sourceType"] != "graph":
            continue
        for path_id in (rec.get("pathIds") or []):
            if path_id not in cited_path_ids:
                cited_path_ids.append(path_id)
    graph_refs = _graph_refs_from_result(graph_result, cited_path_ids)
    return {
        "answer": answer, "status": status, "citations": citations,
        "mode": mode, "retrievalMode": "hybrid",
        "retrievalStatus": retrieval_status, "retrievalDetails": details,
        "message": message, "graphRefs": graph_refs,
    }
