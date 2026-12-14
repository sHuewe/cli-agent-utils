"""Deterministic editorial contracts, without a model."""
from pathlib import Path
import json
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1] / "flow/source_knowledge"
sys.path.insert(0, str(ROOT))
import editorial as e
import pipeline as p


def fact(ident, text="A verified configuration fact."):
    return {"id": ident, "statement": text, "topic": "Setup", "category": "configuration",
            "audience": "both", "evidence": [{"path": "src/a.py", "start_line": 1, "end_line": 2}]}


def test_examples_and_invalid_config():
    for path in (ROOT / "examples").glob("*.json"):
        if path.stem.startswith(("documentation-", "howto")):
            e.configuration(json.loads(path.read_text(encoding="utf-8")))
    with pytest.raises(ValueError):
        e.configuration({"max_facts": 0})
    with pytest.raises(ValueError):
        e.configuration({"articles": [{"title": "x", "goal": "y", "audience": "unknown"}]})


def test_required_design_questions():
    spec = {"chapters": [{"title": "Architecture", "goal": "Explain architecture", "questions": ["What components?"]}],
            "questions": ["How do they communicate?"]}
    task = {"context": {"payload": {"spec": spec, "allow_additional_chapters": False}}}
    chapter = {**spec["chapters"][0], "questions": ["What components?", "How do they communicate?"]}
    e.validate("design", {"chapters": [chapter]}, task)
    with pytest.raises(ValueError, match="required question"):
        e.validate("design", {"chapters": spec["chapters"]}, task)


def test_selection_partition_and_essential_budget():
    cfg = e.configuration({"max_facts": 1})
    article = e.target("howto", "howto", {"title": "Setup", "goal": "Start it", "questions": []}, 0)
    knowledge = {"items": [fact("a"), fact("b")]}
    task = e.selection_tasks("howto", knowledge, [article], cfg, "en")[0]
    value = {"assignments": [{"item_id": "a", "target_id": article["id"], "priority": "essential"},
                             {"item_id": "b", "target_id": None, "priority": "irrelevant"}]}
    e.validate("select", value, task)
    with pytest.raises(ValueError, match="exactly once"):
        e.validate("select", {"assignments": value["assignments"][:1]}, task)
    items, essential, omitted = e.choose([("essential", fact("a")), ("supporting", fact("b"))], cfg)
    assert [i["id"] for i in items] == essential == ["a"]
    assert omitted[0]["item_id"] == "b"
    with pytest.raises(ValueError, match="Essential evidence exceeds"):
        e.choose([("essential", fact("a")), ("essential", fact("b"))], cfg)


def test_coverage_and_publication(tmp_path):
    target = e.target("howto", "howto", {"title": "Setup", "goal": "Start it", "questions": []}, 0)
    payload = {"target": target, "items": [fact("a")], "essential_ids": ["a"]}
    row = e.task("howto", "review", payload, omitted=[])
    answer = {"body": "The setup uses a verified configuration.", "summary": "Setup configuration.",
              "used_item_ids": ["a"], "coverage": [{"question_id": "q1", "status": "partial", "reason": "Start command missing.",
                                                    "item_ids": ["a"]}]}
    e.validate("review", answer, row)
    with pytest.raises(ValueError, match="every question"):
        e.validate("review", {**answer, "coverage": []}, row)
    with pytest.raises(ValueError, match="Essential"):
        e.validate("review", {**answer, "used_item_ids": []}, row)
    path = tmp_path / e.BASE / "howto/review" / (row["key"] + ".json")
    path.parent.mkdir(parents=True)
    path.write_bytes(p.encoded(answer))
    assert e.publish(tmp_path, "howto", [row], {})["status"] == "ok"
    assert e.publish(tmp_path, "howto", [row], {})["status"] == "unchanged"
    report = json.loads((tmp_path / "source-knowledge/howto/coverage.json").read_text())
    assert report["sections"][0]["questions"][0]["status"] == "partial"
    (tmp_path / "source-knowledge/howto/manual.md").write_text("Manual")
    with pytest.raises(ValueError, match="manually changed"):
        e.publish(tmp_path, "howto", [row], {})


def save(root, mode, stage, row, value):
    path = root / e.BASE / mode / stage / (row["key"] + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(p.encoded(value))


def test_howto_end_to_end_with_verified_gap(tmp_path):
    from test_source_knowledge import ready
    inventory, knowledge, topics = ready(tmp_path)
    raw = {"articles": [{"title": "Lifecycle", "goal": "Start the application",
                         "questions": ["Which function starts the application?"],
                         "source_paths": ["src/a/main.py"]}], "gap_chunks": 1}
    rows = e.run(tmp_path, "howto", "select", raw)["tasks"]
    assert rows
    for row in rows:
        payload = row["context"]["payload"]
        save(tmp_path, "howto", "select", row, {"assignments": [
            {"item_id": i["id"], "target_id": payload["targets"][0]["id"], "priority": "supporting"}
            for i in payload["items"]]})
    gap = e.run(tmp_path, "howto", "gap", raw)["tasks"]
    assert len(gap) == 1
    assert gap[0]["scan"]["path"] == "src/a/main.py"
    assert "def start()" in gap[0]["context"]["payload"]["chunk"]
    claim = {"audience": "developer", "category": "interface", "topic": "Startup",
             "statement": "The start function returns True.",
             "evidence": [{"start_line": 1, "end_line": 2}]}
    save(tmp_path, "howto", "gap", gap[0], {"items": [claim]})
    review = e.run(tmp_path, "howto", "gap-review", raw)["tasks"][0]
    with pytest.raises(ValueError, match="outside source chunk"):
        e.validate("gap-review", {"items": [{**claim, "evidence": [{"start_line": 1, "end_line": 99}]}]}, review)
    save(tmp_path, "howto", "gap-review", review, {"items": [claim]})
    write = e.run(tmp_path, "howto", "write", raw)["tasks"][0]
    payload = write["context"]["payload"]
    assert len(payload["essential_ids"]) == 1
    answer = {"body": "The start function returns True.", "summary": "Startup behavior.",
              "used_item_ids": payload["essential_ids"],
              "coverage": [{"question_id": "q1", "status": "answered", "reason": "Verified source.",
                            "item_ids": payload["essential_ids"]}]}
    save(tmp_path, "howto", "write", write, answer)
    final = e.run(tmp_path, "howto", "review", raw)["tasks"][0]
    save(tmp_path, "howto", "review", final, answer)
    assert e.run(tmp_path, "howto", "publish", raw)["status"] == "ok"
    assert "start function" in next((tmp_path / "source-knowledge/howto").glob("lifecycle-*.md")).read_text()
    assert e.run(tmp_path, "howto", "publish", raw)["status"] == "unchanged"


def test_documentation_question_driven_end_to_end(tmp_path, monkeypatch):
    from test_source_knowledge import ready
    ready(tmp_path)
    overview = {"project": "Example lifecycle software.", "views": {"functional": "Lifecycle functions."},
                "chapters": {"functional": [{"title": "Lifecycle", "description": "Startup and shutdown."}]}}
    monkeypatch.setattr(e, "outline", lambda *args: overview)
    raw = {"documentation_spec": {"allow_additional_chapters": False, "functional": {"chapters": [
        {"title": "Lifecycle", "goal": "Explain lifecycle", "questions": ["How does it work?"]},
        {"title": "Constraints", "goal": "Explain constraints", "questions": ["What are the limits?"]}]}}}
    design = e.run(tmp_path, "docs", "design", raw)["tasks"][0]
    save(tmp_path, "docs", "design", design,
         {"chapters": design["context"]["payload"]["spec"]["chapters"]})
    for row in e.run(tmp_path, "docs", "select", raw)["tasks"]:
        payload = row["context"]["payload"]
        save(tmp_path, "docs", "select", row, {"assignments": [
            {"item_id": i["id"], "target_id": payload["targets"][0]["id"], "priority": "essential"}
            for i in payload["items"]]})
    writes = e.run(tmp_path, "docs", "write", raw)["tasks"]
    assert len(writes) == 2
    for row in writes:
        payload = row["context"]["payload"]
        ids = payload["essential_ids"]
        assert len(payload["neighbors"]) == 1
        answer = {"body": "Lifecycle behavior is verified." if ids else "No supported constraints are known.",
                  "summary": "Lifecycle behavior." if ids else "Constraints not evidenced.",
                  "used_item_ids": ids,
                  "coverage": [{"question_id": "q1", "status": "answered" if ids else "missing_evidence",
                                "reason": "Verified source." if ids else "No assigned evidence.", "item_ids": ids}]}
        save(tmp_path, "docs", "write", row, answer)
    for row in e.run(tmp_path, "docs", "review", raw)["tasks"]:
        assert len(row["context"]["payload"]["other_drafts"]) == 1
        save(tmp_path, "docs", "review", row, row["context"]["payload"]["draft"])
    assert e.run(tmp_path, "docs", "publish", raw)["status"] == "ok"
    report = json.loads((tmp_path / "source-knowledge/docs/coverage.json").read_text())
    assert [s["questions"][0]["status"] for s in report["sections"]] == ["answered", "missing_evidence"]
    document = (tmp_path / "source-knowledge/docs/functional-documentation.md").read_text()
    assert document.index("## Lifecycle") < document.index("## Constraints")
