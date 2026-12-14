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
    return {"audience":"user","category":"behavior","topic":"Lifecycle","statement":f"The file {task['path']} defines a lifecycle function.",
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
    if mode == "docs":
        assert (target/"documentation.md").read_text(encoding="utf-8").startswith("> **AI-generated content**")
    else:
        assert all("AI-generated content" not in file.read_text(encoding="utf-8") for file in target.rglob("*.md"))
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
                assert step["workspace_access"]=="none"
                assert step["overwrite_output"] is False


def test_system_prompt_roles_are_scoped_to_model_steps():
    workspace = ROOT.parents[1]
    expected = {
        "phase-b.toml": {"extract": "extract", "review": "review-source",
                         "review_retry_1": "review-source", "review_retry_2": "review-source"},
        "phase-c.toml": {"group": "topics"},
        "okf/phase-e.toml": {"write": "write-okf", "review": "review-okf"},
        "documentation/phase-e.toml": {"write": "write-docs", "review": "review-docs"},
        "documentation/run.toml": {name: "editorial" for name in ("design","select","write","review")},
        "howto/run.toml": {name: "editorial" for name in ("select","gap","gap_review","write","review")},
        "documentation/outline.toml": {name: "structure-docs" for name in
            ("summary","reduce_1","reduce_2","design","assign","describe","abstract")},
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
    assert set(result["files"]) == {"src/app.py"}
    assert {task["path"] for task in result["tasks"]} == set(result["files"])


@pytest.mark.parametrize("root", [
    "flow", "flow/other", "flow/source_knowledge", "flow/source_knowledge/system",
    "flow/okf/v4", "flow/okf/v4/prompts",
])
def test_explicit_source_root_cannot_select_pipeline_infrastructure(tmp_path, root):
    write(tmp_path, root + "/source.py", "def internal(): pass\n")
    write(tmp_path, p.CONFIG, {"source_roots": [root]})
    with pytest.raises(ValueError, match="Source root is excluded"):
        p.inventory(tmp_path)


def audience_ready(root):
    a=seed(root)
    for task in a["tasks"]:
        rows=[claim(task)]
        if task["path"]=="src/a/main.py":
            rows.extend([
                {**claim(task), "audience":"developer",
                 "statement":"The start function implements lifecycle initialization."},
                {**claim(task), "audience":"both",
                 "statement":"The start function returns a boolean result."},
            ])
        write(root,f"{p.STATE}/extractions/{task['key']}.json",{"items":rows})
    for task in p.extraction_review_tasks(root,a)["tasks"]:
        proposal=p.load(root,task["proposal"])
        write(root,f"{p.STATE}/extraction-reviews/{task['key']}.json",{"status":"ok",**proposal})
    k=p.collect(root,a)
    write(root,p.STATE+"/knowledge.json",k)
    for task in p.topic_tasks(root,k)["tasks"]:
        write(root,f"{p.STATE}/topic-reviews/{task['key']}.json",{"groups":[{"title":"Lifecycle","item_ids":task["item_ids"]}]})
    t=p.registry(root,k)
    write(root,p.STATE+"/topics.json",t)
    return k,t


def test_audience_required_and_validated(tmp_path):
    a=seed(tmp_path)
    task=a["tasks"][0]
    row=claim(task)
    del row["audience"]
    with pytest.raises(ValueError,match="Invalid knowledge item fields"):
        p.item_rows({"items":[row]},task)
    row["audience"]="unknown"
    with pytest.raises(ValueError,match="Invalid knowledge audience"):
        p.item_rows({"items":[row]},task)
    for audience in ("user","developer","both"):
        row["audience"]=audience
        assert p.item_rows({"items":[row]},task)[0]["audience"]==audience
    import jsonschema
    for name in ("items","items-review"):
        schema=json.loads((ROOT/"schemas"/(name+".json")).read_text())
        result={"items":[row]}
        if name=="items-review":
            result["status"]="ok"
        jsonschema.validate(result,schema)
        row["audience"]="unknown"
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(result,schema)
        row["audience"]="both"


@pytest.mark.parametrize("mode,layout",[("okf","single"),("docs","single"),("docs","multi")])
def test_audience_views_and_cross_links(tmp_path,mode,layout):
    write(tmp_path,p.CONFIG,{"document_layout":layout})
    k,t=audience_ready(tmp_path)
    assert len(t["topics"])==2
    functional,technical=t["topics"]
    assert functional["view"]=="functional"
    assert functional["audiences"]==["both","user"]
    assert technical["view"]=="technical"
    assert technical["audiences"]==["developer"]
    assert technical["id"] in functional["related"]
    assert functional["id"] in technical["related"]
    planned=p.plan(tmp_path,mode,k,t)
    assert len(planned["tasks"])==2
    assert {i for task in planned["tasks"] for i in task["item_ids"]}=={i["id"] for i in k["items"]}
    assert sum(len(task["item_ids"]) for task in planned["tasks"])==len(k["items"])
    f,d=planned["tasks"]
    assert f["view"]=="functional" and d["view"]=="technical"
    for task in planned["tasks"]:
        payload=p.load(tmp_path,task["payload"])
        assert payload["view"]==task["view"]
        assert {p.audience_view(i["audience"]) for i in payload["items"]}=={task["view"]}
        write(tmp_path,f"{p.STATE}/{mode}/drafts/{task['key']}.json",
              {"body":"A documented lifecycle function.\n\n### Details\n\nFurther details.","covered_item_ids":task["item_ids"]})
    write(tmp_path,f"{p.STATE}/{mode}/plan.json",planned)
    for task in p.section_review_tasks(tmp_path,mode,planned)["tasks"]:
        draft=p.load(tmp_path,task["draft"])
        write(tmp_path,f"{p.STATE}/{mode}/reviews/{task['key']}.json",{"status":"ok",**draft})
    assert p.run(tmp_path,"publish",mode)["status"]=="ok"
    target=tmp_path/"source-knowledge"/mode
    if mode=="okf":
        assert f["path"].startswith("behavior/")
        assert d["path"].startswith("technical/behavior/")
        assert "(technical/index.md)" in (target/"index.md").read_text()
        assert "(behavior/index.md)" in (target/"technical/index.md").read_text()
        assert (target/"technical/behavior/index.md").is_file()
        assert "(../"+d["path"]+")" in (target/f["path"]).read_text()
        assert "(../../"+f["path"]+")" in (target/d["path"]).read_text()
    elif layout=="single":
        doc=(target/"documentation.md").read_text()
        assert doc.index("## Functional documentation")<doc.index("## Technical documentation")
        assert "#### Details" in doc
        assert "(#"+d["id"]+")" in doc
        assert "(#"+f["id"]+")" in doc
    else:
        assert f["path"]=="functional-documentation.md"
        assert d["path"]=="technical-documentation.md"
        index=(target/"index.md").read_text()
        assert index.index(f["path"])<index.index(d["path"])
        assert "("+d["path"]+"#"+d["id"]+")" in (target/f["path"]).read_text()
        assert "("+f["path"]+"#"+f["id"]+")" in (target/d["path"]).read_text()
    assert p.run(tmp_path,"publish",mode)["status"]=="unchanged"


def test_demote_headings_preserves_code():
    body="### Heading\n\n~~~python\n### literal\n~~~\n\n#### Subheading"
    assert p.demote_headings(body)=="#### Heading\n\n~~~python\n### literal\n~~~\n\n##### Subheading"


@pytest.mark.parametrize("encoding,expected", [
    ("utf-8","utf-8"), ("utf-8-sig","utf-8-sig"),
    ("utf-16","utf-16"), ("utf-32","utf-32"),
    ("cp1252","cp1252"), ("iso8859-1","cp1252"),
])
def test_inventory_decodes_source_and_preserves_original_hash(tmp_path,encoding,expected):
    rel="src/test/resources/mapping.properties"
    path=tmp_path/rel
    path.parent.mkdir(parents=True)
    text="name=Grüße\r\ncity=Köln\r\n"
    original=text.encode(encoding)
    path.write_bytes(original)
    a=p.inventory(tmp_path)
    assert a["files"][rel]["encoding"]==expected
    assert a["files"][rel]["sha256"]==p.digest(original)
    assert a["files"][rel]["line_count"]==2
    task=a["tasks"][0]
    assert task["encoding"]==expected
    assert (tmp_path/task["chunk"]).read_text(encoding="utf-8")=="1: name=Grüße\n2: city=Köln\n"
    assert path.read_bytes()==original
    write(tmp_path,p.STATE+"/a.json",a)
    assert p.current_a(tmp_path)==a


def test_multiple_legacy_properties_and_windows_punctuation(tmp_path):
    (tmp_path/"src").mkdir()
    for name,value in [("a","Grüße"),("b","Preis 10 € – gültig")]:
        path=tmp_path/f"src/{name}.properties"
        path.write_bytes(("value="+value).encode("cp1252"))
    (tmp_path/"src/utf8.properties").write_text("value=Grüße",encoding="utf-8")
    a=p.inventory(tmp_path)
    assert len(a["files"])==3
    assert a["files"]["src/a.properties"]["encoding"]=="cp1252"
    assert a["files"]["src/b.properties"]["encoding"]=="cp1252"
    assert a["files"]["src/utf8.properties"]["encoding"]=="utf-8"


def test_explicit_encoding_rules_and_stale_inventory(tmp_path):
    (tmp_path/"src").mkdir()
    path=tmp_path/"src/mapping.properties"
    path.write_bytes("name=Grüße".encode("latin-1"))
    a=p.inventory(tmp_path)
    write(tmp_path,p.STATE+"/a.json",a)
    write(tmp_path,p.CONFIG,{"encodings":{"*.properties":"ISO-8859-1"}})
    # Later phases use the persisted configuration until Phase A is rerun.
    assert p.current_a(tmp_path)==a
    b=p.inventory(tmp_path)
    assert b["files"]["src/mapping.properties"]["encoding"]=="iso8859-1"
    assert a["tasks"][0]["key"]!=b["tasks"][0]["key"]
    assert a["files"]["src/mapping.properties"]["sha256"]==b["files"]["src/mapping.properties"]["sha256"]


@pytest.mark.parametrize("raw",[b"abc\x00def",b"abc\x01def",b"abc\x81def",b"\xff\xfe\x00"])
def test_binary_or_invalid_bom_not_silently_decoded(tmp_path,raw):
    (tmp_path/"src").mkdir()
    (tmp_path/"src/data.properties").write_bytes(raw)
    with pytest.raises(ValueError,match="binary|Cannot decode"):
        p.inventory(tmp_path)


def test_invalid_and_conflicting_encoding_rules(tmp_path):
    (tmp_path/"src").mkdir()
    (tmp_path/"src/a.properties").write_bytes(b"a=b")
    write(tmp_path,p.CONFIG,{"encodings":{"*.properties":"base64_codec"}})
    with pytest.raises(ValueError,match="Unsupported encoding"):
        p.inventory(tmp_path)
    write(tmp_path,p.CONFIG,{"encodings":{"*.properties":"cp1252","src/a.*":"latin-1"}})
    with pytest.raises(ValueError,match="Conflicting encoding"):
        p.inventory(tmp_path)
    (tmp_path/"src/a.properties").write_bytes("a=b".encode("utf-16"))
    write(tmp_path,p.CONFIG,{"encodings":{"*.properties":"cp1252"}})
    with pytest.raises(ValueError,match="contradicts BOM"):
        p.inventory(tmp_path)


def test_physical_line_numbers_preserved():
    assert p.source_lines("a\u2028b\r\nc\rd\n")==["a\u2028b","c","d"]
    assert p.source_lines("")==[]
    assert p.source_lines("\n")==[""]


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"])
def test_json_unicode_without_bom_and_valid_control_contents(tmp_path, encoding):
    (tmp_path/"src").mkdir()
    path=tmp_path/"src/response.json"
    text='{"text":"a\u007fb\u0085c"}'
    path.write_bytes(text.encode(encoding))
    a=p.inventory(tmp_path)
    assert a["files"]["src/response.json"]["encoding"]==encoding
    assert a["files"]["src/response.json"]["sha256"]==p.digest(path.read_bytes())
    chunk=(tmp_path/a["tasks"][0]["chunk"]).read_text(encoding="utf-8")
    assert chunk=="1: "+text+"\n"


@pytest.mark.parametrize("raw", [b'{"text":"a\x00b"}', b'{"text":"a\x01b"}', b'\x00\x01\x02\x03'])
def test_json_invalid_control_characters_still_rejected(tmp_path, raw):
    (tmp_path/"src").mkdir()
    (tmp_path/"src/response.json").write_bytes(raw)
    with pytest.raises(ValueError,match="binary|Cannot decode"):
        p.inventory(tmp_path)


def test_json_del_control_in_invalid_json_is_not_accepted(tmp_path):
    (tmp_path/"src").mkdir()
    (tmp_path/"src/response.json").write_bytes(b'not json\x7f')
    with pytest.raises(ValueError,match="U\\+007F"):
        p.inventory(tmp_path)


def test_json_utf16_without_bom_does_not_override_explicit_encoding(tmp_path):
    (tmp_path/"src").mkdir()
    (tmp_path/"src/response.json").write_bytes('{"text":"test"}'.encode("utf-16-le"))
    write(tmp_path,p.CONFIG,{"encodings":{"*.json":"utf-8"}})
    with pytest.raises(ValueError,match="binary"):
        p.inventory(tmp_path)


@pytest.mark.parametrize("folder", [".cli-agent", "target", ".gradle", ".cache", "node_modules", ".tox", ".next"])
def test_inventory_excludes_agent_state_and_build_caches(tmp_path, folder):
    write(tmp_path, "src/app.py", "def app(): return True\n")
    for prefix in ("src/", "src/module/", ""):
        write(tmp_path, prefix+folder+"/state.json", "ignored")
        # A binary file in an excluded folder must not abort source discovery.
        (tmp_path/(prefix+folder+"/state.json")).write_bytes(b"\x00\x01")
    write(tmp_path, p.CONFIG, {"include":["*.py","*.json"]})
    a=p.inventory(tmp_path)
    assert set(a["files"])=={"src/app.py"}


@pytest.mark.parametrize("root", [".cli-agent", "module/target", "module/.gradle"])
def test_inventory_cannot_explicitly_select_excluded_cache(tmp_path,root):
    write(tmp_path,root+"/state.json",{})
    write(tmp_path,p.CONFIG,{"source_roots":[root]})
    with pytest.raises(ValueError,match="Source root is excluded"):
        p.inventory(tmp_path)


def test_inventory_source_roots_and_recursive_excludes(tmp_path):
    for rel in ("src/main/App.java","src/test/Test.java","src/test/resources/data.json","other/app.py"):
        write(tmp_path,rel,"source")
    write(tmp_path,p.CONFIG,{"source_roots":["src"],"exclude":["src/test/resources"]})
    assert set(p.inventory(tmp_path)["files"])=={"src/main/App.java","src/test/Test.java"}


def test_default_source_scope_does_not_read_workspace_siblings(tmp_path, monkeypatch):
    for rel in ("src/main/App.java", "src/test/Test.java", "flow/old/flow.toml",
                "flow/other/code.py", "docs/manual.md", "pom.xml", ".cli-agent/project.toml"):
        write(tmp_path, rel, "source")
    # Prove that scanning starts at src rather than traversing the workspace.
    walk = p.os.walk
    starts = []
    def checked_walk(path, **kwargs):
        starts.append(path)
        assert path == tmp_path/"src"
        return walk(path, **kwargs)
    monkeypatch.setattr(p.os, "walk", checked_walk)
    a = p.inventory(tmp_path)
    assert starts == [tmp_path/"src"]
    assert a["config"]["source_roots"] == ["src"]
    assert set(a["files"]) == {"src/main/App.java", "src/test/Test.java"}


def test_named_source_roots_and_explicit_files(tmp_path):
    for rel in ("backend/src/App.java", "frontend/src/app.ts", "pom.xml",
                "backend/README.md", "README.md", "flow/other/code.py",
                "backend/target/generated.java", "unrelated/secret.json"):
        write(tmp_path, rel, "source")
    write(tmp_path, p.CONFIG, {
        "source_roots": ["backend/src", "frontend/src"],
        "source_files": ["pom.xml", "backend/README.md"],
    })
    a = p.inventory(tmp_path)
    assert set(a["files"]) == {"backend/src/App.java", "frontend/src/app.ts",
                               "pom.xml", "backend/README.md"}
    write(tmp_path, p.STATE+"/a.json", a)
    assert p.current_a(tmp_path) == a
    write(tmp_path, p.CONFIG, {
        "source_roots": ["backend/src", "frontend/src"],
        "source_files": ["pom.xml"],
    })
    assert p.current_a(tmp_path)==a
    b=p.inventory(tmp_path)
    assert "backend/README.md" not in b["files"]


@pytest.mark.parametrize("root", [".", "./", "./src", "src/..", "src/../other", "src/.", "src/ ", "..", "/tmp", "C:/src", "*"])
def test_workspace_root_and_ambiguous_source_paths_are_rejected(tmp_path, root):
    write(tmp_path, "src/app.py", "source")
    write(tmp_path, p.CONFIG, {"source_roots": [root]})
    with pytest.raises(ValueError, match="Invalid source path"):
        p.inventory(tmp_path)


def test_missing_default_root_requires_explicit_scope(tmp_path):
    write(tmp_path, "app.py", "source")
    with pytest.raises(ValueError, match="configure source_roots"):
        p.inventory(tmp_path)
    write(tmp_path, p.CONFIG, {"source_roots": [], "source_files": ["app.py"]})
    assert set(p.inventory(tmp_path)["files"]) == {"app.py"}


@pytest.mark.parametrize("rel", ["flow/other/code.py", ".cli-agent/project.toml", "src/target/file.java"])
def test_explicit_file_cannot_bypass_exclusions(tmp_path, rel):
    write(tmp_path, "src/app.py", "source")
    write(tmp_path, rel, "source")
    write(tmp_path, p.CONFIG, {"source_files": [rel]})
    with pytest.raises(ValueError, match="Explicit source file is excluded"):
        p.inventory(tmp_path)


def test_phase_a_static_script_arguments_are_authoritative(tmp_path):
    import subprocess
    for rel in ("backend/src/App.java", "backend/src/generated/skip.java",
                "frontend/src/app.ts", "pom.xml", "flow/code.py",
                "src/ignored.py", "other/ignored.py"):
        write(tmp_path, rel, "source")
    # Old scope must not override explicit TOML arguments.
    write(tmp_path,p.CONFIG,{"source_roots":["."],"source_files":["flow/code.py"],
                             "exclude":["backend/src"],"include":["*.py"]})
    flow=tomllib.loads((ROOT/"phase-a.toml").read_text(encoding="utf-8"))
    args=flow["steps"][0]["python_script"]["args"]
    assert args==["inventory"]
    assert flow["input_defaults"] == p.DEFAULT
    assert set(flow["inputs"]) == set(p.DEFAULT)
    result=subprocess.run([sys.executable,str(ROOT/"pipeline.py"),"inventory",
                           "--source-roots","backend/src","frontend/src",
                           "--source-files","pom.xml",
                           "--exclude","backend/src/generated","--include",
                           "--language","de","--document-layout","multi",
                           "--max-chunk-chars","5000","--max-chunk-lines","90",
                           "--chapter-batch-size","12","--chapter-max-topics","12",
                           "--chapter-min-topics","3","--chapter-evidence-samples","1",
                           "--chapter-evidence-chars","160"],
                          cwd=tmp_path,input="{}",text=True,capture_output=True,check=True)
    a=json.loads(result.stdout)
    assert set(a["files"])=={"backend/src/App.java","frontend/src/app.ts","pom.xml"}
    assert a["config"]["language"]=="de"
    assert a["config"]["document_layout"]=="multi"
    assert a["config"]["max_chunk_chars"]==5000
    assert a["config"]["max_chunk_lines"]==90
    assert {field:a["config"][field] for field in p.CHAPTER_DEFAULTS}=={
        "chapter_batch_size":12,"chapter_max_topics":12,"chapter_min_topics":3,
        "chapter_evidence_samples":1,"chapter_evidence_chars":160}
    write(tmp_path,p.STATE+"/a.json",a)
    (tmp_path/p.CONFIG).unlink()
    result=subprocess.run([sys.executable,str(ROOT/"pipeline.py"),"scan-tasks"],
                          cwd=tmp_path,input="{}",text=True,capture_output=True,check=True)
    assert json.loads(result.stdout)=={"tasks":a["tasks"]}
    assert p.current_a(tmp_path)==a


def test_persisted_configuration_cannot_expand_to_workspace(tmp_path):
    a=seed(tmp_path)
    a["config"]["source_roots"]=["."]
    write(tmp_path,p.STATE+"/a.json",a)
    with pytest.raises(ValueError,match="Invalid source path"):
        p.current_a(tmp_path)


def test_invalid_extraction_is_forwarded_to_review_and_not_accepted(tmp_path):
    a=seed(tmp_path)
    for task in a["tasks"]:
        row=claim(task)
        if task["path"]=="src/a/main.py":
            row["evidence"][0]["end_line"]=999
        write(tmp_path,f"{p.STATE}/extractions/{task['key']}.json",{"items":[row]})
    tasks=p.extraction_review_tasks(tmp_path,a)["tasks"]
    bad=next(t for t in tasks if t["path"]=="src/a/main.py")
    good=next(t for t in tasks if t["path"]=="src/b/main.py")
    assert "expected 1..2, got 1..999" in bad["validation_errors"][0]
    assert not good["validation_errors"]
    original={t["key"]:t for t in a["tasks"]}
    for task in tasks:
        write(tmp_path,f"{p.STATE}/extraction-reviews/{task['key']}.json",
              {"status":"ok","items":[claim(original[task["scan_key"]])]})
    assert p.review_retry_tasks(tmp_path,a,1)=={"tasks":[]}
    assert p.review_retry_tasks(tmp_path,a,2)=={"tasks":[]}
    assert len(p.collect(tmp_path,a)["items"])==2
    # Invalid proposal remains available, unmodified.
    assert p.load(tmp_path,bad["proposal"])["items"][0]["evidence"][0]["end_line"]==999


def test_targeted_review_retries_preserve_valid_checkpoints(tmp_path):
    a=seed(tmp_path)
    for task in a["tasks"]:
        write(tmp_path,f"{p.STATE}/extractions/{task['key']}.json",{"items":[claim(task)]})
    tasks=p.extraction_review_tasks(tmp_path,a)["tasks"]
    original={t["key"]:t for t in a["tasks"]}
    good,bad=tasks
    correct=claim(original[bad["scan_key"]])
    bad_row={**correct,"evidence":[{"start_line":1,"end_line":999}]}
    for task in tasks:
        row=bad_row if task==bad else claim(original[task["scan_key"]])
        write(tmp_path,f"{p.STATE}/extraction-reviews/{task['key']}.json",{"status":"ok","items":[row]})
    valid_path=tmp_path/f"{p.STATE}/extraction-reviews/{good['key']}.json"
    saved=valid_path.read_bytes()
    retry=p.review_retry_tasks(tmp_path,a,1)["tasks"]
    assert len(retry)==1
    first=retry[0]
    assert first["scan_key"]==bad["scan_key"]
    assert first["previous_review"].endswith(bad["key"]+".json")
    assert first["previous_review_errors"]
    write(tmp_path,p.review_path(first),{"status":"unresolved","items":[correct]})
    second=p.review_retry_tasks(tmp_path,a,2)["tasks"][0]
    assert second["key"]!=first["key"]
    assert second["previous_review"].endswith(first["key"]+".json")
    with pytest.raises(ValueError,match="Unresolved extraction reviews"):
        p.collect(tmp_path,a)
    write(tmp_path,p.review_path(second),{"status":"ok","items":[correct]})
    assert len(p.collect(tmp_path,a)["items"])==2
    assert valid_path.read_bytes()==saved
    assert p.review_retry_tasks(tmp_path,a,1)["tasks"]==retry
    assert p.review_retry_tasks(tmp_path,a,2)["tasks"]==[second]


@pytest.mark.parametrize("legacy_revision",[p.EXTRACT_V1,p.EXTRACT_V1_CRLF])
def test_existing_extraction_keys_survive_review_only_upgrade(tmp_path,monkeypatch,legacy_revision):
    monkeypatch.setitem(p.STAGE_REVISIONS,"extract",legacy_revision)
    a=seed(tmp_path)
    monkeypatch.setitem(p.STAGE_REVISIONS,"extract",p.EXTRACT_V1)
    monkeypatch.setitem(p.STAGE_REVISIONS,"review","new-review-revision")
    assert p.current_a(tmp_path)==a
    assert p.inventory(tmp_path)["tasks"]==a["tasks"]
    monkeypatch.setitem(p.STAGE_REVISIONS,"extract","new-extraction-revision")
    with pytest.raises(ValueError,match="Inventory task bindings are stale"):
        p.current_a(tmp_path)


def test_failed_reviews_report_all_remaining_chunks(tmp_path):
    a=seed(tmp_path)
    for task in a["tasks"]:
        write(tmp_path,f"{p.STATE}/extractions/{task['key']}.json",{"items":[claim(task)]})
    for task in p.extraction_review_tasks(tmp_path,a)["tasks"]:
        write(tmp_path,f"{p.STATE}/extraction-reviews/{task['key']}.json",{"status":"unresolved","items":[]})
    for n in (1,2):
        for task in p.review_retry_tasks(tmp_path,a,n)["tasks"]:
            write(tmp_path,p.review_path(task),{"status":"unresolved","items":[]})
    with pytest.raises(ValueError) as err:
        p.collect(tmp_path,a)
    message=str(err.value)
    assert "src/a/main.py" in message and "src/b/main.py" in message
    assert "checkpoint" in message


def test_source_model_steps_have_minimal_workspace_tool_policy():
    for path in ROOT.rglob("*.toml"):
        flow = tomllib.loads(path.read_text(encoding="utf-8"))
        for step in flow["steps"]:
            if "prompt_file" not in step:
                continue
            assert step["workspace_access"] == "none"
            assert step["tool_policy"]["allowed_tools"] == []
            assert not step.get("with_mcp")
            assert not step.get("with_data")
            assert not step.get("add_web_context")


def test_all_model_preparation_steps_inline_the_context():
    for path in ROOT.rglob("*.toml"):
        flow=tomllib.loads(path.read_text(encoding="utf-8"))
        steps={step["id"]:step for step in flow["steps"]}
        for step in steps.values():
            if "prompt_file" not in step:
                continue
            producer=steps[step["foreach"].split(".")[1]]
            args=producer["python_script"]["args"]
            if producer["python_script"]["path"].endswith("/editorial.py"):
                # Editorial tasks contain their payload directly, rather than
                # loading immutable payload references through pipeline.py.
                import editorial
                assert args[0] in editorial.STAGES
                assert args[1] in ("docs", "howto")
                assert step["vars"]["task"] == "${item}"
                continue
            assert args[0] in p.INLINE_CONTEXT_FIELDS
            assert "--inline-context" in args


@pytest.mark.parametrize("mode",["okf","docs"])
def test_inline_model_context_preserves_keys_and_delivers_only_assigned_data(tmp_path,mode):
    a,k,t=ready(tmp_path)
    for action,canonical in [
        ("scan-tasks",{"tasks":a["tasks"]}),
        ("extract-review",p.extraction_review_tasks(tmp_path,a)),
        ("topic-tasks",p.topic_tasks(tmp_path,k)),
        ("write-tasks",{"tasks":p.plan(tmp_path,mode,k,t)["tasks"]}),
    ]:
        enriched=p.inline_model_context(tmp_path,action,canonical)
        for old,new in zip(canonical["tasks"],enriched["tasks"]):
            assert {key:value for key,value in new.items() if key!="context"}==old
            assert set(new["context"])==set(p.INLINE_CONTEXT_FIELDS[action])
            for field,value in new["context"].items():
                if field=="chunk":
                    assert value==(tmp_path/old[field]).read_bytes().decode("utf-8")
                else:
                    assert value==p.load(tmp_path,old[field])
    planned=p.plan(tmp_path,mode,k,t)
    for task in planned["tasks"]:
        write(tmp_path,f"{p.STATE}/{mode}/drafts/{task['key']}.json",
              {"body":"A lifecycle function is provided by both source files.","covered_item_ids":task["item_ids"]})
    review=p.section_review_tasks(tmp_path,mode,planned)
    enriched=p.inline_model_context(tmp_path,"section-review",review)
    for old,new in zip(review["tasks"],enriched["tasks"]):
        assert old["key"]==new["key"]
        assert new["context"]=={field:p.load(tmp_path,old[field]) for field in ("payload","draft")}


def test_inline_retry_context_and_missing_previous_review(tmp_path):
    a=seed(tmp_path)
    for task in a["tasks"]:
        write(tmp_path,f"{p.STATE}/extractions/{task['key']}.json",{"items":[claim(task)]})
    first=p.extraction_review_tasks(tmp_path,a)["tasks"][0]
    write(tmp_path,p.review_path(first),{"status":"unresolved","items":[]})
    retry=p.review_retry_tasks(tmp_path,a,1)
    enriched=p.inline_model_context(tmp_path,"review-retry",retry)
    for old,new in zip(retry["tasks"],enriched["tasks"]):
        assert new["key"]==old["key"]
        assert new["context"]["previous_review"]==(p.load(tmp_path,old["previous_review"]) if old["previous_review"] else None)
        assert new["context"]["proposal"]==p.load(tmp_path,old["proposal"])


def test_transport_compatibility_only_reverses_known_prompt_changes(tmp_path,monkeypatch):
    for rel,pairs in p.PROMPT_TRANSPORT_COMPAT.items():
        current=(ROOT/rel).read_bytes()
        expected=current
        for old,new in pairs:
            assert new.encode() in expected
            expected=expected.replace(new.encode(),old.encode(),1)
        assert p.prompt_contract_bytes(ROOT/rel)==expected
    rel="prompts/extract.md"
    path=tmp_path/rel
    path.parent.mkdir()
    raw=(ROOT/rel).read_bytes()
    path.write_bytes(raw+b"\nNew semantic requirement.\n")
    expected=p.prompt_contract_bytes(ROOT/rel)
    monkeypatch.setattr(p,"ROOT",tmp_path)
    assert p.prompt_contract_bytes(path)==expected+b"\nNew semantic requirement.\n"


def test_structured_republication_preserves_single_layout_plan_and_reviews(tmp_path):
    from documentation_structure import prepare, prepare_abstract_parts, prepare_abstracts
    k,t=audience_ready(tmp_path)
    planned=p.plan(tmp_path,"docs",k,t)
    assert planned["layout"]=="single"
    write(tmp_path,f"{p.STATE}/docs/plan.json",planned)
    for task in planned["tasks"]:
        write(tmp_path,f"{p.STATE}/docs/drafts/{task['key']}.json",{
            "body":"A documented lifecycle function.\n\n### Details\n\nFurther details.\n\n~~~python\n### literal\n~~~",
            "covered_item_ids":task["item_ids"],
        })
    review=p.section_review_tasks(tmp_path,"docs",planned)
    for task in review["tasks"]:
        draft=p.load(tmp_path,task["draft"])
        write(tmp_path,f"{p.STATE}/docs/reviews/{task['key']}.json",{"status":"ok",**draft})
    assert p.run(tmp_path,"publish","docs")["status"]=="ok"
    target=tmp_path/"source-knowledge/docs"
    assert (target/"documentation.md").is_file()
    old_state={f.relative_to(tmp_path).as_posix():f.read_bytes()
               for f in (tmp_path/p.STATE/"docs").rglob("*.json")}
    tasks=prepare(tmp_path,k,t,planned)
    for task in tasks["chapters"]:
        write(tmp_path,f"{p.STATE}/docs/chapters/{task['key']}.json",{"chapters":[{
            "title":"Lifecycle", "description":"Covers lifecycle responsibilities and behavior.",
            "topic_ids":task["topic_ids"],
        }]})
    for part in prepare_abstract_parts(tmp_path,k,t,planned):
        write(tmp_path,f"{p.STATE}/docs/abstract-parts/{part['key']}.json",{
            "summary":"The software supports starting and stopping the application.",
            "chapters":[{"id":i,"stage":1} for i in part["chapter_ids"]],
        })
    abstract=prepare_abstracts(tmp_path, k,t,planned)[0]
    project_intro = ("The software provides functions for controlling the documented lifecycle. "
                     "It starts and stops the application. "
                     "These operations support management of the application lifecycle.")
    write(tmp_path,f"{p.STATE}/docs/abstracts/{abstract['key']}.json",{
        "project":project_intro,
        "views":[{"view":view,"abstract":"Describes the evidenced lifecycle functions and their responsibilities."}
                 for view in abstract["views"]],
    })
    for action in ("docs-chapters","docs-abstract-part","docs-abstract"):
        result=p.run(tmp_path,action,"docs")
        inlined=p.inline_model_context(tmp_path,action,result)
        assert all(task["context"]["payload"]["language"]=="en" for task in inlined["tasks"])
    assert p.run(tmp_path,"publish-structured-docs","docs")["status"]=="ok"
    assert not (target/"documentation.md").exists()
    assert p.run(tmp_path,"publish-structured-docs","docs")["status"]=="unchanged"
    assert p.section_review_tasks(tmp_path,"docs",planned)==review
    for path,raw in old_state.items():
        assert (tmp_path/path).read_bytes()==raw
    index=(target/"index.md").read_text(encoding="utf-8")
    assert "## Project overview" in index
    label = ("> **AI-generated content** — assembled from AI-generated source knowledge. "
             "Section-review model metadata is unavailable.\n\n")
    assert index.startswith(label + "# Software documentation\n\n## Project overview\n\n" + project_intro + "\n\n")
    f,d=planned["tasks"]
    for task,other in ((f,d),(d,f)):
        doc=(target/f"{task['view']}-documentation.md").read_text(encoding="utf-8")
        assert doc.startswith(label + "# " + p.VIEW_TITLES[task["view"]] + "\n\n" + project_intro + "\n\n## Overview\n")
        assert doc.count(project_intro)==1
        assert doc.index(project_intro) < doc.index("## Contents")
        assert "## Contents" in doc
        assert "## Lifecycle" in doc
        assert f'### {task["title"]}' in doc
        assert "#### Details" in doc
        assert "~~~python\n### literal\n~~~" in doc
        assert f'<a id="{task["id"]}"></a>' in doc
        assert f'({other["view"]}-documentation.md#{other["id"]})' in doc
        assert f'](#{task["id"]})' not in doc.split("## Lifecycle")[0]
    write(tmp_path,"source-knowledge/docs/manual.md","manual")
    with pytest.raises(ValueError,match="manually changed"):
        p.run(tmp_path,"publish-structured-docs","docs")


def test_bounded_chapter_partition_and_section_order(tmp_path):
    from documentation_structure import (prepare, prepare_abstract_parts, prepare_abstracts,
                                         validate_chapters, validate_abstract_part, read_structure, render)
    items=[{"id":f"i-{i}","statement":f"Verified feature number {i} is available."}
           for i in range(53)]
    topics={"topics":[{"id":f"t-{i}","title":f"Feature {i:03}",
                       "view":"functional","category":("behavior" if i % 2 else "configuration"),"item_ids":[f"i-{i}"],
                       "related":[]} for i in range(53)]}
    planned={"language":"en","tasks":[{"id":f"s-{i}","topic":f"t-{i}",
                                      "title":f"Feature {i:03}","view":"functional",
                                      "category":("behavior" if i % 2 else "configuration"),"path":"documentation.md"} for i in range(53)]}
    knowledge={"items":items}
    tasks=prepare(tmp_path,knowledge,topics,planned)
    assert sum(len(t["topic_ids"]) for t in tasks["chapters"])==53
    assert all(len(t["topic_ids"])<=24 for t in tasks["chapters"])
    assert any(len({row["category"] for row in p.load(tmp_path, task["payload"])["topics"]}) > 1
               for task in tasks["chapters"])
    order=[]
    by_chapter={}
    for task in tasks["chapters"]:
        ids=list(reversed(task["topic_ids"]))
        n=task["min_groups"]
        size,extra=divmod(len(ids),n)
        offset=0
        chapters=[]
        for i in range(n):
            chunk=ids[offset:offset+size+(i<extra)]
            offset+=len(chunk)
            chapters.append({"title":f"Feature group {i+1}","description":"Describes related verified feature behavior.",
                             "topic_ids":chunk})
            order.extend(chunk)
            by_chapter[p.key("chapter", ["functional", sorted(chunk)])] = chunk
        decision={"chapters":chapters}
        validate_chapters(decision,task)
        write(tmp_path,f"{p.STATE}/docs/chapters/{task['key']}.json",decision)
        broken={"chapters":[{**g,"topic_ids":list(g["topic_ids"])} for g in chapters]}
        broken["chapters"][0]["topic_ids"][0]="unknown"
        with pytest.raises(ValueError,match="partition mismatch"):
            validate_chapters(broken,task)
    chapter_rows=[]
    parts=prepare_abstract_parts(tmp_path,knowledge,topics,planned)
    for part in parts:
        assert len(part["chapter_ids"])<=6
        chapter_order=list(reversed(part["chapter_ids"]))
        decision={"summary":"The verified software provides multiple documented functional features.",
                  "chapters":[{"id":ident,"stage":i%5} for i,ident in enumerate(chapter_order)]}
        validate_abstract_part(decision,part)
        broken={**decision,"chapters":decision["chapters"][:-1]}
        with pytest.raises(ValueError,match="partition mismatch"):
            validate_abstract_part(broken,part)
        write(tmp_path,f"{p.STATE}/docs/abstract-parts/{part['key']}.json",decision)
        chapter_rows.extend(decision["chapters"])
    abstract=prepare_abstracts(tmp_path,knowledge,topics,planned)[0]
    decision={"project":"The verified software provides multiple documented functional features.",
              "views":[{"view":"functional","abstract":"Describes the behavior of the verified functional features."}]}
    write(tmp_path,f"{p.STATE}/docs/abstracts/{abstract['key']}.json",decision)
    order=[ident for row in sorted(chapter_rows,key=lambda row:row["stage"]) for ident in by_chapter[row["id"]]]
    structure=read_structure(tmp_path,knowledge,topics,planned)
    sections=[(task,"Reviewed body.\n\n### Details","- source.py:1–2") for task in planned["tasks"]]
    docs=render(sections,structure,lambda task: [])
    assert "technical-documentation.md" not in docs
    doc=docs["functional-documentation.md"].decode()
    assert "## Feature group" in doc
    assert "#### Details" in doc
    positions=[doc.index(f'<a id="s-{ident[2:]}"></a>') for ident in order]
    assert positions==sorted(positions)
    assert doc.count('<a id="s-')==53
    assert doc.count("Reviewed body.")==53
    assert "](#s-" not in doc


@pytest.mark.parametrize("field,value", [
    ("max_chunk_chars", 0), ("max_chunk_chars", 10001),
    ("max_chunk_lines", 181), ("max_chunk_lines", -1),
    ("max_chunk_lines", True), ("max_chunk_chars", "5000"),
])
def test_invalid_chunk_limits(field, value):
    with pytest.raises(ValueError, match=field):
        p.normalize_config({field: value})


def test_configurable_chunk_boundaries_and_checkpoint_reuse(tmp_path):
    write(tmp_path, "src/large.py", "".join(f"line_{i:03d} = 1\n" for i in range(190)))
    write(tmp_path, "src/small.py", "x = 1\n")
    default = p.inventory(tmp_path)
    assert default["config"]["max_chunk_chars"] == 10000
    assert default["config"]["max_chunk_lines"] == 180
    assert [(t["start"], t["end"]) for t in default["tasks"] if t["path"] == "src/large.py"] == [(1,180),(181,190)]
    write(tmp_path,p.STATE+"/a.json",default)
    write(tmp_path,p.CONFIG,{"max_chunk_lines":90,"max_chunk_chars":5000})
    assert p.current_a(tmp_path) == default
    reduced = p.inventory(tmp_path)
    large = [t for t in reduced["tasks"] if t["path"] == "src/large.py"]
    assert [(t["start"],t["end"]) for t in large] == [(1,90),(91,180),(181,190)]
    # The trailing chunk and the small file are byte-identical.
    assert next(t for t in default["tasks"] if t["path"]=="src/large.py" and t["start"]==181) == large[-1]
    assert next(t for t in default["tasks"] if t["path"]=="src/small.py") == next(t for t in reduced["tasks"] if t["path"]=="src/small.py")
    write(tmp_path,p.STATE+"/a.json",reduced)
    (tmp_path/p.CONFIG).unlink()
    assert p.current_a(tmp_path)==reduced
    assert p.load(tmp_path,p.STATE+"/a.json")["config"]["max_chunk_lines"]==90


def test_chunk_character_budget_and_long_line():
    lines = ["x"*40]*5
    assert [(a,b) for a,b,_ in p.chunks(lines,max_chars=100,max_lines=180)] == [(1,2),(3,4),(5,5)]
    with pytest.raises(ValueError,match="exceeds chunk limit"):
        list(p.chunks(["x"*101],max_chars=100))


def test_legacy_inventory_without_chunk_settings_is_reusable(tmp_path):
    a=seed(tmp_path)
    for field in {**p.CHUNK_DEFAULTS, **p.CHAPTER_DEFAULTS}:
        del a["config"][field]
    write(tmp_path,p.STATE+"/a.json",a)
    assert p.current_a(tmp_path)==a
    regenerated=p.inventory(tmp_path)
    assert regenerated["tasks"]==a["tasks"]
    assert regenerated["fingerprint"]==a["fingerprint"]
    assert regenerated["config"]["max_chunk_chars"]==10000


def test_abstract_context_remains_bounded_for_large_documents(tmp_path):
    from documentation_structure import prepare, prepare_abstract_parts, prepare_abstracts, read_structure
    count=600
    knowledge={"items":[{"id":f"i-{i}","statement":"The source provides a verified capability."} for i in range(count)]}
    topics={"topics":[{"id":f"t-{i}","title":f"Feature {i:03}",
                      "view":"functional","category":"behavior","item_ids":[f"i-{i}"],"related":[]}
                     for i in range(count)]}
    planned={"language":"en","tasks":[{"topic":f"t-{i}"} for i in range(count)]}
    for task in prepare(tmp_path,knowledge,topics,planned)["chapters"]:
        ids=task["topic_ids"]
        groups=task["min_groups"]
        size,extra=divmod(len(ids),groups)
        chapters=[]
        offset=0
        for n in range(groups):
            members=ids[offset:offset+size+(n<extra)]
            offset+=len(members)
            chapters.append({"title":f"Group {n}", "description":"The group contains related source capabilities.","topic_ids":members})
        write(tmp_path,f"{p.STATE}/docs/chapters/{task['key']}.json",{"chapters":chapters})
    parts=prepare_abstract_parts(tmp_path,knowledge,topics,planned)
    assert len(parts)>8
    for part in parts:
        assert len(part["chapter_ids"])<=6
        write(tmp_path,f"{p.STATE}/docs/abstract-parts/{part['key']}.json",{
            "summary":"Verified source capabilities support the documented software.",
            "chapters":[{"id":i,"stage":2} for i in part["chapter_ids"]],
        })
    final=prepare_abstracts(tmp_path,knowledge,topics,planned)[0]
    payload=p.load(tmp_path,final["payload"])
    assert len(payload["coverage"][0]["summaries"])==8
    assert "chapter_ids" not in final
    write(tmp_path,f"{p.STATE}/docs/abstracts/{final['key']}.json",{
        "project":"The software provides verified capabilities for its users.",
        "views":[{"view":"functional","abstract":"The documented features implement the verified capabilities."}],
    })
    structure=read_structure(tmp_path,knowledge,topics,planned)
    assert {i for chapter in structure["chapters"]["functional"] for i in chapter["topic_ids"]}=={f"t-{i}" for i in range(count)}


@pytest.mark.parametrize("overrides", [
    {"chapter_batch_size":0}, {"chapter_batch_size":25},
    {"chapter_max_topics":17}, {"chapter_min_topics":17},
    {"chapter_max_topics":2,"chapter_min_topics":3},
    {"chapter_evidence_samples":3}, {"chapter_evidence_chars":241},
    {"chapter_evidence_chars":True},
])
def test_invalid_chapter_settings(overrides):
    with pytest.raises(ValueError,match="Invalid chapter_"):
        p.normalize_config(overrides)


def test_configurable_outline_batches_and_partition(tmp_path):
    from documentation_structure import prepare, validate_chapters
    count=25
    knowledge={"items":[{"id":f"i-{i}-{n}","statement":"x"*300}
                        for i in range(count) for n in range(2)]}
    topics={"topics":[{"id":f"t-{i}","title":f"Feature {i:03}",
                      "view":"functional","category":"behavior",
                      "item_ids":[f"i-{i}-0",f"i-{i}-1"],"related":[]}
                     for i in range(count)]}
    planned={"language":"en","tasks":[{"topic":f"t-{i}"} for i in range(count)]}
    default=prepare(tmp_path,knowledge,topics,planned)
    assert default==prepare(tmp_path,knowledge,topics,planned,chapter_config=p.CHAPTER_DEFAULTS)
    cfg={**p.CHAPTER_DEFAULTS,"chapter_batch_size":12,"chapter_max_topics":4,
         "chapter_min_topics":3,"chapter_evidence_samples":1,"chapter_evidence_chars":160}
    tasks=prepare(tmp_path,knowledge,topics,planned,chapter_config=cfg)["chapters"]
    assert {i for task in tasks for i in task["topic_ids"]}=={f"t-{i}" for i in range(count)}
    assert sum(len(task["topic_ids"]) for task in tasks)==count
    for task in tasks:
        assert len(task["topic_ids"])<=12
        assert task["max_topics"]==4
        payload=p.load(tmp_path,task["payload"])
        assert all(row["examples"]==["x"*160] for row in payload["topics"])
        n=task["min_groups"]
        size,extra=divmod(len(task["topic_ids"]),n)
        offset=0
        chapters=[]
        for i in range(n):
            members=task["topic_ids"][offset:offset+size+(i<extra)]
            offset+=len(members)
            chapters.append({"title":f"Group {i}","description":"The group contains related source capabilities.","topic_ids":members})
        validate_chapters({"chapters":chapters},task)
    assert not ({task["key"] for task in tasks}&{task["key"] for task in default["chapters"]})


def test_chapter_settings_preserve_upstream_state_and_drive_republish(tmp_path):
    from documentation_structure import prepare_abstract_parts, prepare_abstracts
    k,t=audience_ready(tmp_path)
    planned=p.plan(tmp_path,"docs",k,t)
    write(tmp_path,f"{p.STATE}/docs/plan.json",planned)
    for task in planned["tasks"]:
        write(tmp_path,f"{p.STATE}/docs/drafts/{task['key']}.json",{
            "body":"The software provides documented lifecycle functions.",
            "covered_item_ids":task["item_ids"]})
    review=p.section_review_tasks(tmp_path,"docs",planned)
    for task in review["tasks"]:
        write(tmp_path,f"{p.STATE}/docs/reviews/{task['key']}.json",{
            "status":"ok",**p.load(tmp_path,task["draft"])})
    old=p.current_a(tmp_path)
    cfg={**old["config"],"chapter_evidence_chars":12,"chapter_batch_size":1}
    new=p.inventory(tmp_path,cfg)
    assert old["tasks"]==new["tasks"]
    assert old["fingerprint"]==new["fingerprint"]
    write(tmp_path,p.STATE+"/a.json",new)
    assert p.plan(tmp_path,"docs",k,t)==planned
    assert p.section_review_tasks(tmp_path,"docs",planned)==review
    for task in p.run(tmp_path,"docs-chapters","docs")["tasks"]:
        assert len(task["topic_ids"])==1
        assert all(len(s)<=12 for row in p.load(tmp_path,task["payload"])["topics"] for s in row["examples"])
        write(tmp_path,f"{p.STATE}/docs/chapters/{task['key']}.json",{"chapters":[{
            "title":"Lifecycle","description":"The chapter covers lifecycle functionality.",
            "topic_ids":task["topic_ids"]}]})
    for task in p.run(tmp_path,"docs-abstract-part","docs")["tasks"]:
        write(tmp_path,f"{p.STATE}/docs/abstract-parts/{task['key']}.json",{
            "summary":"The software provides documented lifecycle functions.",
            "chapters":[{"id":i,"stage":1} for i in task["chapter_ids"]]})
    for task in p.run(tmp_path,"docs-abstract","docs")["tasks"]:
        write(tmp_path,f"{p.STATE}/docs/abstracts/{task['key']}.json",{
            "project":"The software provides documented lifecycle functions.",
            "views":[{"view":v,"abstract":"The software supports documented lifecycle functions."} for v in task["views"]]})
    assert p.run(tmp_path,"publish-structured-docs","docs")["status"]=="ok"


def test_global_outline_republish_without_phase_a(tmp_path):
    import global_outline as g
    k,t=audience_ready(tmp_path)
    planned=p.plan(tmp_path,"docs",k,t)
    write(tmp_path,f"{p.STATE}/docs/plan.json",planned)
    for task in planned["tasks"]:
        write(tmp_path,f"{p.STATE}/docs/drafts/{task['key']}.json",{
            "body":"The software provides documented lifecycle functions.",
            "covered_item_ids":task["item_ids"]})
    for task in p.section_review_tasks(tmp_path,"docs",planned)["tasks"]:
        write(tmp_path,f"{p.STATE}/docs/reviews/{task['key']}.json",{
            "status":"ok",**p.load(tmp_path,task["draft"])})
    inventory=(tmp_path/p.STATE/"a.json").read_bytes()
    def complete(action, make):
        tasks=p.run(tmp_path,action,"docs")["tasks"]
        for task in tasks:
            value=make(task)
            g.validate(action,value,task)
            write(tmp_path,f"{p.STATE}/docs/global/{action}/{task['key']}.json",value)
        return tasks
    complete("docs-global-summary",lambda t:{"summary":"Software starts and stops application lifecycle functions."})
    assert complete("docs-global-reduce-1",lambda t: {})==[]
    assert complete("docs-global-reduce-2",lambda t: {})==[]
    design=complete("docs-global-design",lambda t:{"chapters":[{"title":"Lifecycle",
                    "scope":"Application startup and shutdown functions."}]})
    write(tmp_path,g.CONFIG,'[chapters]\nbatch_size=1\nevidence_chars=50\n')
    assert p.run(tmp_path,"docs-global-design","docs")["tasks"]==design
    complete("docs-global-assign",lambda t:{"assignments":[{"topic_id":i,"chapter_id":"c01"} for i in t["topic_ids"]]})
    complete("docs-global-describe",lambda t:{"description":"The chapter covers application lifecycle operations."})
    complete("docs-global-abstract",lambda t:{"project":"The software controls the application lifecycle.",
              "views":[{"view":v,"abstract":"The software provides lifecycle operations."} for v in t["views"]]})
    assert p.run(tmp_path,"docs-global-publish","docs")["status"]=="ok"
    assert p.run(tmp_path,"docs-global-publish","docs")["status"]=="unchanged"
    assert (tmp_path/p.STATE/"a.json").read_bytes()==inventory
    assert p.plan(tmp_path,"docs",k,t)==planned
    for view in ("functional","technical"):
        text = (tmp_path/f"source-knowledge/docs/{view}-documentation.md").read_text(encoding="utf-8")
        assert text.startswith("> **AI-generated content**")
        assert "## Lifecycle" in text
    assert (tmp_path/"source-knowledge/docs/index.md").read_text(encoding="utf-8").startswith("> **AI-generated content**")


def test_global_outline_large_reduction_and_assignment_independence(tmp_path):
    import global_outline as g
    count=600
    knowledge={"items":[{"id":f"i-{i}","statement":"The source provides a verified capability."} for i in range(count)]}
    topics={"topics":[{"id":f"t-{i}","title":f"Feature {i:03}",
                       "view":"functional","category":"behavior","item_ids":[f"i-{i}"],"related":[]}
                      for i in range(count)]}
    planned={"language":"en","tasks":[{"topic":f"t-{i}"} for i in range(count)]}
    def complete(action, make):
        tasks=g.tasks(tmp_path,action,knowledge,topics,planned)
        for task in tasks:
            value=make(task)
            g.validate(action,value,task)
            write(tmp_path,f"{p.STATE}/docs/global/{action}/{task['key']}.json",value)
        return tasks
    summaries=complete("docs-global-summary",lambda t:{"summary":"Verified software functions and responsibilities."})
    assert len(summaries)==25
    reduced=complete("docs-global-reduce-1",lambda t:{"summary":"Verified software functions and responsibilities."})
    assert len(reduced)==3
    assert complete("docs-global-reduce-2",lambda t:{})==[]
    design=complete("docs-global-design",lambda t:{"chapters":[
        {"title":"First","scope":"The first set of software capabilities."},
        {"title":"Second","scope":"The second set of software capabilities."}]})
    original=g.tasks(tmp_path,"docs-global-assign",knowledge,topics,planned)
    write(tmp_path,g.CONFIG,'[chapters]\nbatch_size=5\n')
    assert g.tasks(tmp_path,"docs-global-design",knowledge,topics,planned)==design
    assigned=complete("docs-global-assign",lambda t:{"assignments":[
        {"topic_id":i,"chapter_id":"c01" if int(i[2:])%2 else "c02"} for i in t["topic_ids"]]})
    assert len(assigned)>len(original)
    assert all(len(t["topic_ids"])<=5 and t["chapter_ids"]==["c01","c02"] for t in assigned)
    assert sum(len(t["topic_ids"]) for t in assigned)==count
    complete("docs-global-describe",lambda t:{"description":"The chapter describes verified software capabilities."})
    complete("docs-global-abstract",lambda t:{"project":"The software provides verified capabilities.",
              "views":[{"view":"functional","abstract":"The software supports documented functional capabilities."}]})
    structure=g.structure(tmp_path,knowledge,topics,planned)
    assert [c["title"] for c in structure["chapters"]["functional"]]==["First","Second"]
    assert {i for c in structure["chapters"]["functional"] for i in c["topic_ids"]}=={f"t-{i}" for i in range(count)}


def test_phase_a_root_inputs_from_external_script(tmp_path):
    import subprocess
    write(tmp_path, "backend/src/App.java", "class App {}")
    write(tmp_path, "backend/src/generated/Skip.java", "class Skip {}")
    write(tmp_path, "pom.xml", "<project/>")
    # The new invocation is authoritative, even with a stale legacy config.
    write(tmp_path, p.CONFIG, {"source_roots": ["missing"], "language": "wrong"})
    flow = tomllib.loads((ROOT / "phase-a.toml").read_text(encoding="utf-8"))
    settings = {**flow["input_defaults"], "source_roots": ["backend/src"],
                "source_files": ["pom.xml"], "exclude": ["backend/src/generated"],
                "language": "de", "max_chunk_chars": 5000}
    result = subprocess.run(
        [sys.executable, str(ROOT / "pipeline.py"), "inventory"],
        cwd=tmp_path, input=json.dumps({"flow_input": settings}), text=True,
        capture_output=True, check=True,
    )
    a = json.loads(result.stdout)
    assert a["config"] == p.normalize_config(settings)
    assert set(a["files"]) == {"backend/src/App.java", "pom.xml"}
    assert not (tmp_path / "flow").exists()


def test_outline_root_input_contract_and_override(tmp_path):
    import global_outline as g
    for name in ("phase-d", "phase-e", "republish", "outline"):
        flow = tomllib.loads((ROOT / "documentation" / (name + ".toml")).read_text(encoding="utf-8"))
        assert set(flow["inputs"]) == set(g.DEFAULTS)
        assert flow["input_defaults"] == g.DEFAULTS
        for step in flow["steps"]:
            if "flow" in step:
                assert step["input"] == {key: "${input." + key + "}" for key in g.DEFAULTS}
    write(tmp_path, g.CONFIG, "[chapters]\nbatch_size=1\n")
    assert g.config(tmp_path)["batch_size"] == 1
    assert g.config(tmp_path, {**g.DEFAULTS, "batch_size": 8})["batch_size"] == 8
    with pytest.raises(ValueError):
        g.config(tmp_path, {"batch_size": True})


def test_publication_review_attribution_requires_matching_sidecar(tmp_path):
    relative = "review.json"
    path = tmp_path / relative
    path.write_text('{"body":"review"}', encoding="utf-8")
    assert p.review_model_identity(tmp_path, relative) is None
    companion = tmp_path / (relative + ".ai-meta.json")
    record = {
        "schema": "cli-agent.ai-output.v1", "schema_version": 1,
        "ai_generated": True, "content_sha256": p.digest(path.read_bytes()),
        "model": "model<unsafe>", "provider": "openai",
    }
    companion.write_text(json.dumps(record), encoding="utf-8")
    identity = p.review_model_identity(tmp_path, relative)
    assert identity == ("model<unsafe>", "openai")
    label = p.documentation_ai_label([identity, None]).decode("utf-8")
    assert label.startswith("> **AI-generated content**")
    assert "model%3Cunsafe%3E" in label and "<unsafe>" not in label
    assert "Some section-review metadata is unavailable" in label
    path.write_text('{"body":"changed"}', encoding="utf-8")
    assert p.review_model_identity(tmp_path, relative) is None
