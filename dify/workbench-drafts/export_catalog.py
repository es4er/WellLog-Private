"""Export the checked-in DSL for the frontend. No Dify/network execution."""
import hashlib
import json
from pathlib import Path
import zipfile

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
DEST = ROOT / "frontend-ai-workbench/public/dify-workflows"
KEYS = ["supervisor", "plan", "inbound", "quality", "inventory", "outbound", "task"]
TITLES = {
    "start": "输入", "end": "输出", "code": "代码处理", "llm": "模型分析",
    "if-else": "条件分支", "variable-aggregator": "结果汇合",
}


def export():
    status = json.loads((HERE / "import-status.json").read_text(encoding="utf-8"))
    workflows = []
    DEST.mkdir(parents=True, exist_ok=True)
    for key, app in zip(KEYS, status["applications"], strict=True):
        # Normalize before hashing so Git checkout settings cannot invalidate the catalog.
        raw = (HERE / app["file"]).read_text(encoding="utf-8").encode("utf-8")
        doc = yaml.safe_load(raw)
        graph = doc["workflow"]["graph"]
        ids = {n["id"] for n in graph["nodes"]}
        assert len(ids) == len(graph["nodes"])
        assert all(e["source"] in ids and e["target"] in ids for e in graph["edges"])
        for node in graph["nodes"]:
            if node["data"]["type"] == "code":
                compile(node["data"]["code"], app["file"], "exec")
        nodes = [{"id": n["id"], "x": n["position"]["x"], "y": n["position"]["y"],
                  "kind": n["data"]["type"], "kindLabel": TITLES.get(n["data"]["type"], n["data"]["type"]),
                  "title": n["data"]["title"], "description": n["data"].get("desc", ""),
                  "config": {k: v for k, v in n["data"].items()
                             if k not in {"selected", "type", "title", "desc", "_targetBranches"}}}
                 for n in graph["nodes"]]
        edges = [{"id": e["id"], "source": e["source"], "target": e["target"],
                  "branch": {"true": "有证据", "false": "其他情况"}.get(e.get("sourceHandle"), "")}
                 for e in graph["edges"]]
        workflows.append({"id": key, "name": app["name"], "description": doc["app"]["description"],
                          "file": app["file"], "cloudStatus": app["status"], "url": app.get("url"),
                          "sha256": hashlib.sha256(raw).hexdigest(), "nodes": nodes, "edges": edges})
        (DEST / app["file"]).write_bytes(raw)
    catalog = {"schemaVersion": 1, "cloudRecordDate": status["date"], "cloudLimit": status["cloud_limit"],
               "published": status["published"], "executed": status["executed"], "workflows": workflows}
    (DEST / "catalog.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with zipfile.ZipFile(DEST / "welllog-workbench-drafts.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for app in status["applications"]:
            archive.writestr(app["file"], (DEST / app["file"]).read_bytes())
        archive.write(HERE / "import-status.json", "import-status.json")
    print(f"Exported {len(workflows)} workflows; static validation only, no execution.")


if __name__ == "__main__":
    export()
