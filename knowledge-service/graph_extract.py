"""Extract only source-backed mentions and explicit record fields, without LLM guesses."""
import hashlib
import re


EXTRACTOR_VERSION = "records-v2"
BATCH = re.compile(r"\bB\d{11,16}\b")
LOCATION = re.compile(r"\b[A-Z]{1,6}-\d{2}-\d{2}\b")
ORDER = re.compile(r"\b(?:TXN|ST|ADJ|FZ|IN|OUT)\d{12,24}\b")
CODE = re.compile(r"\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+){1,5}\b")
ALIAS = re.compile(r"([\u3400-\u9fffA-Za-z0-9]{2,24})[（(]([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+)[）)]")
NUMBER = re.compile(r"(在手|可用|预留|冻结|账面|实盘|差异)(?:数量)?\s*[:：]?\s*(-?\d+(?:\.\d+)?)")
TERMS = {
    "岗位": ("系统管理员", "库存管理员", "仓管员", "质检员", "PMC计划员", "生产工人"),
    "业务概念": ("库位占用率", "安全库存", "可用库存", "冻结库存", "预留库存", "盘点差异", "库存调整", "库存盘点", "批次追溯", "出库复核", "收货", "质检", "入库", "出库", "移库", "冻结", "解冻", "补货"),
    "资料分类": ("公共资料", "岗位资料", "个人资料"),
    "仓库": ("主仓库",),
    "库区": ("备料区", "待检区", "隔离区", "合格品区"),
}


def code_kind(code):
    return "库区" if code.startswith("ZONE-") else "物料"


def stable_id(kind, value):
    return hashlib.sha256(f"{kind}\0{value}".encode()).hexdigest()


def signature(document):
    return stable_id(EXTRACTOR_VERSION, "|".join(str(document[key]) for key in (
        "id", "version", "file_name", "library", "role_code", "owner")))


def extract_graph(document, source_chunks):
    entities, mentions, facts, chunks = {}, {}, {}, []

    def entity(kind, name):
        name = name.strip()
        key = stable_id(kind, name)
        entities[key] = {"id": key, "name": name, "type": kind}
        return key

    def mention(chunk_id, kind, name):
        key = entity(kind, name)
        mentions[(chunk_id, key)] = {"chunkId": chunk_id, "entityId": key}
        return key

    def fact(chunk_id, subject, predicate, target):
        if subject == target:
            return
        key = stable_id("fact", f"{chunk_id}|{subject}|{predicate}|{target}")
        facts[key] = {"id": key, "subjectId": subject, "objectId": target,
                      "predicate": predicate, "chunkId": chunk_id}

    for position, source in enumerate(source_chunks):
        content = source["content"]
        chunk_id = stable_id("chunk", f"{document['id']}:{document['version']}:{position}")
        chunks.append({"id": chunk_id, "documentId": document["id"], "version": document["version"],
                       "location": source["location"], "text": content})
        for kind, names in TERMS.items():
            for name in names:
                if name in content:
                    mention(chunk_id, kind, name)
        for pattern, kind in ((BATCH, "批次"), (LOCATION, "库位"), (ORDER, "单据")):
            for name in set(pattern.findall(content)):
                mention(chunk_id, kind, name)
        for code in set(CODE.findall(content)):
            if not LOCATION.fullmatch(code):
                mention(chunk_id, code_kind(code), code)
        for name, code in ALIAS.findall(content):
            if not LOCATION.fullmatch(code):
                kind = code_kind(code)
                fact(chunk_id, mention(chunk_id, kind, name), "标识为", mention(chunk_id, kind, code))

        # Relationships below require a structured record, not merely co-occurrence.
        rows = {}
        for line in content.splitlines():
            if not line.strip().startswith("|"):
                continue
            columns = [part.strip().replace("**", "").replace("`", "")
                       for part in line.strip().strip("|").split("|")]
            if len(columns) == 2 and columns[0] not in {"项目", "---", ""}:
                rows[columns[0]] = columns[1]
        if not rows:
            continue
        record = "\n".join(rows.values())
        batches = set(BATCH.findall(record))
        material_fields = "\n".join(value for key, value in rows.items() if "物料" in key)
        materials = {code for code in CODE.findall(material_fields) if not LOCATION.fullmatch(code) and code_kind(code) == "物料"}
        batch_id = entity("批次", next(iter(batches))) if len(batches) == 1 else None
        material_id = entity("物料", next(iter(materials))) if len(materials) == 1 else None
        subject = batch_id or material_id
        if batch_id and material_id:
            fact(chunk_id, batch_id, "属于物料", material_id)
        if subject:
            locations = set(LOCATION.findall("\n".join(value for key, value in rows.items()
                                                       if "库位" in key)))
            if len(locations) == 1:
                fact(chunk_id, subject, "存放于", entity("库位", next(iter(locations))))
            for key, value in rows.items():
                if any(label in key for label in ("数量", "库存", "账面", "盘点数", "实盘")):
                    for metric, number in NUMBER.findall(value):
                        fact(chunk_id, subject, metric + "数量", entity("库存指标", metric + "数量 " + number))
                if key == "冻结原因" and len(value) <= 120:
                    fact(chunk_id, subject, "冻结原因", entity("异常原因", value))
                if key in {"库存状态", "单据状态"} and len(value) <= 40:
                    fact(chunk_id, subject, "状态", entity("状态", value))
        orders = set(ORDER.findall(record))
        stocktakes = [name for name in orders if name.startswith("ST")]
        adjustments = set(ORDER.findall("\n".join(value for key, value in rows.items() if "调整单" in key)))
        if len(stocktakes) == 1:
            for adjustment in adjustments:
                if adjustment.startswith("ADJ"):
                    fact(chunk_id, entity("单据", stocktakes[0]), "关联调整单", entity("单据", adjustment))
        for order in orders:
            if batch_id and order.startswith("FZ") and "冻结记录与时间" in rows:
                fact(chunk_id, entity("单据", order), "冻结批次", batch_id)
            if batch_id and order.startswith("TXN") and "INBOUND" in rows.get("流水变化", ""):
                fact(chunk_id, entity("单据", order), "入库批次", batch_id)

    return {
        "document": {"id": document["id"], "version": document["version"],
                     "fileName": document["file_name"], "library": "role" if document["role_code"] else document["library"],
                     "roleCode": document["role_code"], "signature": signature(document)},
        "entities": list(entities.values()), "chunks": chunks,
        "mentions": list(mentions.values()), "facts": list(facts.values()),
    }
