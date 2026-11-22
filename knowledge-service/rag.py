import hashlib
import heapq
import logging
import re
import threading
import time
from collections import OrderedDict

from documents import DocumentError, extract_chunks
from models import REFUSAL, ModelError, pack_vector, verified_response
from storage import KnowledgeError


LOGGER = logging.getLogger(__name__)
TOP_K = 5
MIN_SEMANTIC_SCORE = 0.48
MIN_LEXICAL_COVERAGE = 0.38
INDEX_BATCH_SIZE = 12
MAX_INDEX_ATTEMPTS = 3
QUERY_CACHE_SIZE = 128
QUERY_CACHE_TTL = 600

FOLLOW_UP = re.compile(r"^(它|他|其|该|这个|这条|那它|那这个|那[么些个]|上面|还有呢|然后呢)|\b(it|its|that|those|them)\b", re.I)
QUESTION_TERMS = re.compile(r"[\u3400-\u9fff]+|[a-z0-9]+", re.I)
COMMON_TERMS = {"什么", "如何", "怎么", "请问", "哪些", "多少", "是否", "可以", "告诉", "请告", "the", "is", "of", "to", "what", "how"}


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

    def chat(self, identity, library, question, history, role_code=None):
        query = contextualize(question, history)
        mode = self.models.settings.mode
        insufficient = {"answer": REFUSAL, "status": "insufficient_evidence", "citations": [], "mode": mode}
        try:
            results = self.search(identity, library, query, role_code)
            if not results:
                return insufficient
            source_versions = {(row["document_id"], row["version"]) for _, row in results}
            if not self.store.all_still_active(identity, source_versions):
                return insufficient
            rows = {f"S{index}": (score, row) for index, (score, row) in enumerate(results, 1)}
            evidence = [
                {
                    "id": source_id,
                    "title": row["file_name"],
                    "locator": f"版本 {row['version']} · {row['location']}",
                    "text": row["content"],
                    "score": round(score, 4),
                }
                for source_id, (score, row) in rows.items()
            ]
            result = self.models.answer(query, evidence, identity.user)
            answer, status, references = verified_response(result, set(rows))
            if not self.store.all_still_active(identity, source_versions):
                return insufficient
        except ModelError as cause:
            raise KnowledgeError(503, str(cause)) from cause
        citations = [
            {
                "id": source_id,
                "documentId": row["document_id"],
                "fileName": row["file_name"],
                "version": row["version"],
                "location": row["location"],
                "excerpt": row["content"],
            }
            for source_id in references
            for _, row in (rows[source_id],)
        ]
        return {"answer": answer, "status": status, "citations": citations, "mode": mode}
