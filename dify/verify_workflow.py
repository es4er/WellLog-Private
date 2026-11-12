"""Verify the checked-in Dify graph or exercise its published Workflow API."""

import argparse
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen

DSL = Path(__file__).with_name("welllog-private-knowledge.yml")
QUESTION = "库位 Z-07 在什么温度下保存？"
EVIDENCE = [
    {
        "id": "S1",
        "title": "合成仓储演示规程",
        "locator": "第 2 节",
        "text": "库位 Z-07 的保存温度为 18 至 22 摄氏度。",
        "score": 0.92,
    },
]


def verify_local():
    import yaml

    workflow = yaml.safe_load(DSL.read_text(encoding="utf-8"))
    assert workflow["app"]["mode"] == "workflow"
    graph = workflow["workflow"]["graph"]
    nodes = {node["id"]: node["data"] for node in graph["nodes"]}
    assert len(nodes) == len(graph["nodes"])
    assert sum(node["type"] == "start" for node in nodes.values()) == 1
    assert sum(node["type"] == "end" for node in nodes.values()) == 1

    outgoing = {key: [] for key in nodes}
    for edge in graph["edges"]:
        assert edge["source"] in nodes and edge["target"] in nodes
        assert edge["data"]["sourceType"] == nodes[edge["source"]]["type"]
        assert edge["data"]["targetType"] == nodes[edge["target"]]["type"]
        outgoing[edge["source"]].append(edge)
    for identifier, node in nodes.items():
        if node["type"] == "if-else":
            handles = {edge["sourceHandle"] for edge in outgoing[identifier]}
            assert handles == {"false", *(case["case_id"] for case in node["cases"])}

    def execute(question, evidence_json, model_text):
        pending = next(key for key, node in nodes.items() if node["type"] == "start")
        results = {}
        model_calls = 0

        def lookup(selector):
            return results[selector[0]][selector[1]]

        while pending is not None:
            node = nodes[pending]
            kind = node["type"]
            handle = "source"
            if kind == "start":
                results[pending] = {"question": question, "evidence_json": evidence_json}
            elif kind == "code":
                namespace = {}
                exec(compile(node["code"], f"<{node['title']}>", "exec"), namespace)
                args = {item["variable"]: lookup(item["value_selector"]) for item in node["variables"]}
                result = namespace["main"](**args)
                assert set(result) == set(node["outputs"])
                results[pending] = result
            elif kind == "if-else":
                condition = node["cases"][0]["conditions"][0]
                assert condition["comparison_operator"] == "is"
                handle = "true" if lookup(condition["variable_selector"]) == condition["value"] else "false"
            elif kind == "llm":
                model_calls += 1
                results[pending] = {"text": model_text}
            elif kind == "variable-aggregator":
                values = [lookup(selector) for selector in node["variables"] if selector[0] in results]
                assert len(values) == 1
                results[pending] = {"output": values[0]}
            elif kind == "end":
                return {item["variable"]: lookup(item["value_selector"]) for item in node["outputs"]}, model_calls
            else:
                raise AssertionError(f"Unexpected node: {kind}")
            pending = next((edge["target"] for edge in outgoing[pending] if edge["sourceHandle"] == handle), None)
        raise AssertionError("Workflow stopped before output")

    evidence = json.dumps(EVIDENCE, ensure_ascii=False)
    cases = [
        ("回答并引用授权来源", QUESTION, evidence, "保存温度为 18 至 22 摄氏度。[S1]", "answered", ["S1"], 1),
        ("无有效证据直接拒答", QUESTION, "[]", "", "insufficient_evidence", [], 0),
        ("问题太笼统时提示澄清", "怎么办？", evidence, "", "needs_clarification", [], 0),
        ("损坏的证据 JSON", QUESTION, "{", "", "insufficient_evidence", [], 0),
        ("越界引用拦截", QUESTION, evidence, "错误引用。[S9]", "insufficient_evidence", [], 1),
        ("无引用答案拦截", QUESTION, evidence, "没有来源的结论。", "insufficient_evidence", [], 1),
        ("模型报告证据不足", QUESTION, evidence, "INSUFFICIENT_EVIDENCE", "insufficient_evidence", [], 1),
    ]
    for name, query, candidates, model_text, expected, citations, calls in cases:
        output, model_calls = execute(query, candidates, model_text)
        assert output["status"] == expected, (name, output["status"])
        assert json.loads(output["citation_ids_json"]) == citations, name
        assert model_calls == calls, name
        print(f"PASS {name}")


def verify_published():
    base_url = os.environ.get("DIFY_BASE_URL", "").rstrip("/")
    api_key = os.environ.get("DIFY_API_KEY", "")
    if not base_url or not api_key:
        raise SystemExit("请先设置 DIFY_BASE_URL（以 /v1 结尾）与 DIFY_API_KEY。")

    def run(question, evidence):
        payload = {
            "inputs": {"question": question, "evidence_json": json.dumps(evidence, ensure_ascii=False)},
            "response_mode": "blocking",
            "user": "welllog-workflow-verifier",
        }
        request = Request(
            f"{base_url}/workflows/run",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=90) as response:
            data = json.load(response)["data"]
        assert data["status"] == "succeeded", (data["status"], data.get("error"))
        return data["outputs"]

    for question, evidence, expected in [
        ("怎么办？", EVIDENCE, "needs_clarification"),
        (QUESTION, [], "insufficient_evidence"),
        (QUESTION, EVIDENCE, "answered"),
    ]:
        output = run(question, evidence)
        assert output["status"] == expected, (expected, output)
        citations = json.loads(output["citation_ids_json"])
        assert citations == (["S1"] if expected == "answered" else []), output
        if expected == "answered":
            assert "18" in output["answer"] and "22" in output["answer"] and "[S1]" in output["answer"], output
        print(f"PASS 已发布 Dify 工作流 {expected}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--published", action="store_true", help="验证已发布的 Dify Workflow API")
    args = parser.parse_args()
    verify_published() if args.published else verify_local()
