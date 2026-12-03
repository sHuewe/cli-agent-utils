"""Source knowledge contracts and incremental behavior."""
from pathlib import Path
import json
import sys
import tomllib

import pytest

ROOT=Path(__file__).resolve().parents[1]/"flow/source_knowledge"
sys.path.insert(0,str(ROOT))
import pipeline as p


def write(root,rel,value):
    path=root/rel
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(p.encoded(value) if not isinstance(value,str) else value.encode())


def seed(root):
    write(root,"src/a/main.py","def start():\n    return True\n")
    write(root,"src/b/main.py","def stop():\n    return False\n")
    a=p.inventory(root)
    write(root,p.STATE+"/a.json",a)
    return a


def claim(task):
    return {"category":"behavior","topic":"Lifecycle","statement":f"The file {task['path']} defines a lifecycle function.",
            "evidence":[{"start_line":task["start"],"end_line":task["end"]}]}


def ready(root):
    a=seed(root)
    for task in a["tasks"]:
        write(root,f"{p.STATE}/extractions/{task['key']}.json",{"items":[claim(task)]})
    for task in p.extraction_review_tasks(root,a)["tasks"]:
        original=next(t for t in a["tasks"] if t["key"]==task["scan_key"])
        write(root,f"{p.STATE}/extraction-reviews/{task['key']}.json",{"status":"ok","items":[claim(original)]})
    k=p.collect(root,a)
    write(root,p.STATE+"/knowledge.json",k)
    for task in p.topic_tasks(root,k)["tasks"]:
        write(root,f"{p.STATE}/topic-reviews/{task['key']}.json",{"groups":[{"title":"Lifecycle","item_ids":task["item_ids"]}]})
    t=p.registry(root,k)
    write(root,p.STATE+"/topics.json",t)
    return a,k,t


def test_incremental_module_and_deletion(tmp_path):
    a=seed(tmp_path)
    old={t["path"]:t["key"] for t in a["tasks"]}
    write(tmp_path,"src/a/main.py","def start():\n    return False\n")
    b=p.inventory(tmp_path)
    new={t["path"]:t["key"] for t in b["tasks"]}
    assert old["src/a/main.py"]!=new["src/a/main.py"]
    assert old["src/b/main.py"]==new["src/b/main.py"]
    assert b["changes"]["modified"]==["src/a/main.py"]
    (tmp_path/"src/a/main.py").unlink()
    c=p.inventory(tmp_path)
    assert c["changes"]["removed"]==["src/a/main.py"]
    assert len(c["tasks"])==1


def test_scope_and_invalid_evidence(tmp_path):
    a=seed(tmp_path)
    task=a["tasks"][0]
    row=claim(task)
    row["evidence"][0]["end_line"]=999
    with pytest.raises(ValueError,match="outside source chunk"):
        p.item_rows({"items":[row]},task)
    write(tmp_path,"src/a/main.py","changed\n")
    with pytest.raises(ValueError,match="Sources changed"):
        p.current_a(tmp_path)


@pytest.mark.parametrize("mode",["okf","docs"])
def test_publish_both_modes_and_protect_manual_edits(tmp_path,mode):
    a,k,t=ready(tmp_path)
    planned=p.plan(tmp_path,mode,k,t)
    write(tmp_path,f"{p.STATE}/{mode}/plan.json",planned)
    for task in planned["tasks"]:
        write(tmp_path,f"{p.STATE}/{mode}/drafts/{task['key']}.json",
              {"body":"A lifecycle function is provided by both source files.","covered_item_ids":task["item_ids"]})
    for task in p.section_review_tasks(tmp_path,mode,planned)["tasks"]:
        write(tmp_path,f"{p.STATE}/{mode}/reviews/{task['key']}.json",
              {"status":"ok","body":"A lifecycle function is provided by both source files.","covered_item_ids":task["item_ids"]})
    assert p.run(tmp_path,"publish",mode)["status"]=="ok"
    target=tmp_path/"source-knowledge"/mode
    assert (target/"manifest.json").is_file()
    assert p.run(tmp_path,"publish",mode)["status"]=="unchanged"
    assert (target/("index.md" if mode=="okf" else "documentation.md")).is_file()
    write(tmp_path,f"source-knowledge/{mode}/manual.md","manual")
    with pytest.raises(ValueError,match="manually changed"):
        p.run(tmp_path,"publish",mode)


def test_topic_partition_rejects_missing_items(tmp_path):
    _,k,_=ready(tmp_path)
    task=p.topic_tasks(tmp_path,k)["tasks"][0]
    write(tmp_path,f"{p.STATE}/topic-reviews/{task['key']}.json",{"groups":[]})
    with pytest.raises(ValueError,match="partition"):
        p.registry(tmp_path,k)


def test_flow_layout_and_schemas():
    import jsonschema
    for path in ROOT.rglob("*.toml"):
        flow=tomllib.loads(path.read_text())
        assert flow["steps"]
        for step in flow["steps"]:
            if "output_schema" in step:
                schema=Path(__file__).resolve().parents[1]/step["output_schema"]
                jsonschema.Draft202012Validator.check_schema(json.loads(schema.read_text()))
                assert step["workspace_access"]=="read"
                assert step["overwrite_output"] is False


def test_system_prompt_roles_are_scoped_to_model_steps():
    workspace = ROOT.parents[1]
    expected = {
        "phase-b.toml": {"extract": "extract", "review": "review-source"},
        "phase-c.toml": {"group": "topics"},
        "okf/phase-e.toml": {"write": "write-okf", "review": "review-okf"},
        "documentation/phase-e.toml": {"write": "write-docs", "review": "review-docs"},
    }
    for path in ROOT.rglob("*.toml"):
        flow = tomllib.loads(path.read_text(encoding="utf-8"))
        roles = expected.get(path.relative_to(ROOT).as_posix(), {})
        if roles:
            assert flow["system_prompt_file"] == "flow/source_knowledge/system/base.md"
            assert flow["system_prompt_mode"] == "replace"
            assert (workspace / flow["system_prompt_file"]).read_text(encoding="utf-8").strip()
        else:
            assert "system_prompt_file" not in flow
        seen = set()
        for step in flow["steps"]:
            if "prompt_file" in step:
                role = roles[step["id"]]
                seen.add(step["id"])
                assert step["system_prompt_mode"] == "append"
                assert step["system_prompt_file"] == f"flow/source_knowledge/system/{role}.md"
                assert (workspace / step["system_prompt_file"]).read_text(encoding="utf-8").strip()
            else:
                assert "system_prompt_file" not in step
                assert "system_prompt_mode" not in step
        assert seen == set(roles)


@pytest.mark.parametrize("include", [[], ["**/*.py", "**/*.md"]])
def test_inventory_excludes_pipeline_and_required_helpers(tmp_path, include):
    write(tmp_path, "src/app.py", "def app(): return True\n")
    write(tmp_path, "flow/source_knowledge/pipeline.py", "def internal(): pass\n")
    write(tmp_path, "flow/source_knowledge/system/base.md", "Internal instructions\n")
    write(tmp_path, "flow/okf/v4/refine_b.py", "def snapshot(): pass\n")
    write(tmp_path, "flow/okf/v4/migrate_v3.py", "def migrate(): pass\n")
    write(tmp_path, "flow/okf/v4/prompts/review.md", "Internal prompt\n")
    write(tmp_path, "flow/application.py", "def application(): pass\n")
    write(tmp_path, p.CONFIG, {"include": include})
    result = p.inventory(tmp_path)
    assert set(result["files"]) == {"src/app.py", "flow/application.py"}
    assert {task["path"] for task in result["tasks"]} == set(result["files"])


@pytest.mark.parametrize("root", [
    "flow/source_knowledge", "flow/source_knowledge/system",
    "flow/okf/v4", "flow/okf/v4/prompts",
])
def test_explicit_source_root_cannot_select_pipeline_infrastructure(tmp_path, root):
    write(tmp_path, root + "/source.py", "def internal(): pass\n")
    write(tmp_path, p.CONFIG, {"source_roots": [root]})
    with pytest.raises(ValueError, match="Source root is excluded"):
        p.inventory(tmp_path)
