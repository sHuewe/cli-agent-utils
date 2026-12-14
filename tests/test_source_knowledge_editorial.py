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
