"""Run the actual validator subprocesses with task-bound proposal fixtures."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tomllib

import pytest

ROOT = Path(__file__).resolve().parents[1]
OKF = ROOT / "flow/okf/v4"
SOURCE = ROOT / "flow/source_knowledge"


def verdict(root, folder, mode, task, output):
    result = subprocess.run(
        [sys.executable, str(folder / "validate_output.py"), mode],
        input=json.dumps({"item": task, "output": output}, ensure_ascii=True),
        encoding="utf-8", cwd=root, capture_output=True, check=True,
    )
    return json.loads(result.stdout)


def reject(root, folder, mode, task, output, message):
    result = verdict(root, folder, mode, task, output)
    assert result["valid"] is False
    assert message in result["error"]


@pytest.mark.parametrize("folder,names", [
    (OKF, ["phase-b.toml", "phase-c.toml"]),
    (SOURCE, ["phase-a.toml", "phase-b.toml", "phase-c.toml",
              "documentation/phase-d.toml", "documentation/phase-e.toml", "documentation/republish.toml",
              "documentation/outline.toml",
              "okf/phase-d.toml", "okf/phase-e.toml"]),
])
def test_every_json_model_step_has_validator(folder, names):
    for name in names:
        flow = tomllib.loads((folder / name).read_text(encoding="utf-8"))
        for step in flow["steps"]:
            if "prompt_file" not in step:
                assert "output_validator" not in step
                continue
            assert step["response_format"] == "json"
            validator = step["output_validator"]
            assert ROOT / validator["path"] == folder / "validate_output.py"
            assert validator["retries"] == 2
            assert len(validator["args"]) == 1


@pytest.mark.parametrize("ids", [["unknown"], ["other", "other"]])
def test_link_proposals(tmp_path, ids):
    task = {"id": "source", "candidates": [{"id": "other"}]}
    assert verdict(tmp_path, OKF, "links", task,
                   {"source_id": "source", "related_ids": ["other"]}) == {"valid": True}
    reject(tmp_path, OKF, "links", task,
           {"source_id": "source", "related_ids": ids}, "unknown/duplicate IDs")
    reject(tmp_path, OKF, "links", task,
           {"source_id": "wrong", "related_ids": []}, "source_id")


def test_okf_summary_quality_source_repair_and_verification(tmp_path):
    task = {"id": "concept-a", "key": "concept-a--hash", "kind": "existing",
            "title": "Concept A", "knowledge_item_ids": ["ki-a"],
            "knowledge_items": [{"id": "ki-a"}]}
    summary = {"id": task["id"], "summary": "A sufficiently detailed source-based summary.",
               "tags": ["tag"]}
    assert verdict(tmp_path, OKF, "summary", task, summary) == {"valid": True}
    reject(tmp_path, OKF, "summary", task, {**summary, "id": "wrong"}, "expected id")
    keep = {"action": "keep", "reason": "The original remains valid.", "parts": []}
    assert verdict(tmp_path, OKF, "quality", task, keep) == {"valid": True}
    reject(tmp_path, OKF, "quality", task, {**keep, "parts": [{}]}, "Keep review")
    repair = {"id": task["key"], "action": "keep", "title": task["title"],
              "markdown": "", "knowledge_item_ids": ["ki-a"]}
    assert verdict(tmp_path, OKF, "source-repair", task, repair) == {"valid": True}
    reject(tmp_path, OKF, "source-repair", task,
           {**repair, "knowledge_item_ids": ["ki-b"]}, "KI coverage mismatch")
    finding = {"id": task["id"], "missing_item_ids": ["ki-a"], "warnings": ["Needs repair"]}
    # A true negative verification is not a malformed answer.
    assert verdict(tmp_path, OKF, "verification", task, finding) == {"valid": True}
    reject(tmp_path, OKF, "verification", task,
           {**finding, "missing_item_ids": ["ki-b"]}, "Malformed verification")


def test_merge_and_repair(tmp_path):
    body = "The concept records the original source requirements in full."
    task = {"key": "group-a", "members": [{"id": "concept-a", "title": "Concept A"},
                                        {"id": "concept-b", "title": "Concept B"}]}
    proposal = {"group_key": "group-a", "action": "merge", "reason": "Equivalent concepts.",
                "member_ids": ["concept-a", "concept-b"], "title": "Concept A",
                "type": "concept", "body": body, "summary": "A detailed consolidated concept summary.",
                "tags": ["tag"]}
    assert verdict(tmp_path, OKF, "merge", task, proposal) == {"valid": True}
    reject(tmp_path, OKF, "merge", task, {**proposal, "title": "Renamed"},
           "primary concept")
    (tmp_path / "concept.md").write_text("Original content", encoding="utf-8")
    repair_task = {"id": "concept-a", "title": "Concept A", "path": "concept.md",
                   "knowledge_items": [{"id": "ki-a"}]}
    repair = {key: proposal[key] for key in ("title", "type", "body", "summary", "tags")}
    repair.update(id="concept-a", knowledge_item_ids=["ki-a"])
    assert verdict(tmp_path, OKF, "repair", repair_task, repair) == {"valid": True}
    reject(tmp_path, OKF, "repair", repair_task, {**repair, "knowledge_item_ids": ["ki-b"]},
           "cannot change source Knowledge-Item assignments")
    assert (tmp_path / "concept.md").read_text(encoding="utf-8") == "Original content"


def test_extraction_review_and_topic_partition(tmp_path):
    task = {"path": "src/A.java", "start": 10, "end": 20, "source_sha256": "hash"}
    item = {"audience": "developer", "category": "behavior", "topic": "Lifecycle",
            "statement": "The source defines a lifecycle method.",
            "evidence": [{"start_line": 12, "end_line": 14}]}
    assert verdict(tmp_path, SOURCE, "extract", task, {"items": [item]}) == {"valid": True}
    invalid = deepcopy(item)
    invalid["evidence"][0]["end_line"] = 21
    reject(tmp_path, SOURCE, "extract", task, {"items": [invalid]}, "Evidence outside source chunk")
    reject(tmp_path, SOURCE, "extract", task, {"items": [item, item]}, "Duplicate knowledge item")
    review_task = {k: v for k, v in task.items() if k != "source_sha256"}
    assert verdict(tmp_path, SOURCE, "review", review_task,
                   {"status": "ok", "items": [item]}) == {"valid": True}
    assert verdict(tmp_path, SOURCE, "review", review_task,
                   {"status": "unresolved", "items": []}) == {"valid": True}
    reject(tmp_path, SOURCE, "review", review_task,
           {"status": "ok", "items": [invalid]}, "Evidence outside source chunk")
    group_task = {"item_ids": ["ki-a", "ki-b"]}
    group = {"groups": [{"title": "Lifecycle", "item_ids": ["ki-a", "ki-b"]}]}
    assert verdict(tmp_path, SOURCE, "topics", group_task, group) == {"valid": True}
    reject(tmp_path, SOURCE, "topics", group_task,
           {"groups": [{"title": "Lifecycle", "item_ids": ["ki-a", "ki-a"]}]}, "partition")


@pytest.mark.parametrize("mode", ["write", "section-review"])
def test_section_proposals(tmp_path, mode):
    task = {"id": "section-a", "item_ids": ["ki-a"]}
    output = {"body": "### API\nThe operation uses the documented interface.",
              "covered_item_ids": ["ki-a"]}
    if mode == "section-review":
        output["status"] = "ok"
    assert verdict(tmp_path, SOURCE, mode, task, output) == {"valid": True}
    for bad_body in ("The [linked interface](api.md) is documented.",
                     'The <a href="api.md">interface</a> is documented.'):
        reject(tmp_path, SOURCE, mode, task, {**output, "body": bad_body},
               "Generated links/HTML not permitted")
    reject(tmp_path, SOURCE, mode, task, {**output, "covered_item_ids": ["ki-b"]},
           "does not account for all assigned Knowledge Items")


def test_theme_group_validator_subprocess(tmp_path):
    task = {"themes": [{"id": f"tag-{i}"} for i in range(10)],
            "min_groups": 1, "max_groups": 2, "min_themes": 5, "max_themes": 80}
    output = {"groups": [{"title": "Operations", "theme_ids": [f"tag-{i}" for i in range(10)]}]}
    assert verdict(tmp_path, OKF, "theme-groups", task, output) == {"valid": True}
    output["groups"][0]["theme_ids"][0] = "unknown"
    reject(tmp_path, OKF, "theme-groups", task, output, "unknown=")


def test_navigation_validator_subprocesses(tmp_path):
    description = "Covers operational planning and coordination responsibilities."
    task = {"themes": [{"id": f"tag-{i}"} for i in range(30)],
            "min_groups": 2, "max_groups": 3, "min_themes": 5, "max_themes": 24}
    output = {"description": description, "groups": [
        {"title": "Planning", "description": description, "theme_ids": [f"tag-{i}" for i in range(15)]},
        {"title": "Coordination", "description": description, "theme_ids": [f"tag-{i}" for i in range(15, 30)]},
    ]}
    assert verdict(tmp_path, OKF, "navigation-refinement", task, output) == {"valid": True}
    output["groups"][0]["theme_ids"][0] = "unknown"
    reject(tmp_path, OKF, "navigation-refinement", task, output, "unknown=")
    task = {"items": [{"id": "theme:planning"}]}
    output = {"descriptions": [{"id": "theme:planning", "description": description}]}
    assert verdict(tmp_path, OKF, "navigation-descriptions", task, output) == {"valid": True}
    output["descriptions"][0]["description"] = "4 Concepts"
    reject(tmp_path, OKF, "navigation-descriptions", task, output, "informative")
    task = {"nodes": [{"id": "n-first"}, {"id": "n-second"}], "max_roots": 2,
            "max_children": 12, "max_depth": 3}
    output = {"roots": ["g1"], "groups": [
        {"id": "g1", "title": "Operations", "description": description, "children": ["n-first", "n-second"]}
    ]}
    assert verdict(tmp_path, OKF, "navigation-tree", task, output) == {"valid": True}
    output["groups"][0]["children"][0] = "g1"
    reject(tmp_path, OKF, "navigation-tree", task, output, "cyclic")


def test_documentation_structure_validator_subprocesses(tmp_path):
    task={"topic_ids":["t1","t2","t3"],"min_groups":1,"max_groups":1,
          "min_topics":3,"max_topics":16}
    output={"chapters":[{"title":"Lifecycle","description":"Covers verified lifecycle functions.",
                         "topic_ids":["t2","t1","t3"]}]}
    assert verdict(tmp_path,SOURCE,"docs-chapters",task,output)=={"valid":True}
    output["chapters"][0]["topic_ids"][0]="t1"
    reject(tmp_path,SOURCE,"docs-chapters",task,output,"partition mismatch")
    task={"view":"functional","chapter_ids":["f1","f2"]}
    output={"summary":"The verified software provides documented lifecycle functions.",
            "chapters":[{"id":"f2","stage":0},{"id":"f1","stage":1}]}
    assert verdict(tmp_path,SOURCE,"docs-abstract-part",task,output)=={"valid":True}
    for ids in (["f1"], ["f1","f1"], ["f1","t1"], ["f1","unknown"]):
        invalid={**output,"chapters":[{"id":i,"stage":1} for i in ids]}
        reject(tmp_path,SOURCE,"docs-abstract-part",task,invalid,"partition mismatch")
    invalid=deepcopy(output)
    invalid["chapters"][0]["stage"]=5
    reject(tmp_path,SOURCE,"docs-abstract-part",task,invalid,"Reading stage")
    task={"views":["functional","technical"]}
    output={"project":"The verified software provides documented lifecycle functions.",
            "views":[{"view":view,"abstract":"Describes the verified lifecycle functions and responsibilities."}
                     for view in task["views"]]}
    assert verdict(tmp_path,SOURCE,"docs-abstract",task,output)=={"valid":True}
    output["views"].pop()
    reject(tmp_path,SOURCE,"docs-abstract",task,output,"partition mismatch")


def test_global_outline_validator_subprocesses(tmp_path):
    task={"topic_ids":["t1","t2"],"chapter_ids":["c01","c02"]}
    output={"assignments":[{"topic_id":"t1","chapter_id":"c01"},
                           {"topic_id":"t2","chapter_id":"c02"}]}
    assert verdict(tmp_path,SOURCE,"docs-global-assign",task,output)=={"valid":True}
    reject(tmp_path,SOURCE,"docs-global-assign",task,{"assignments":output["assignments"][:1]},"partition mismatch")
    invalid=deepcopy(output)
    invalid["assignments"][0]["chapter_id"]="c03"
    reject(tmp_path,SOURCE,"docs-global-assign",task,invalid,"Unknown chapter ID")
