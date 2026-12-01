"""Source-item conservation when Phase B rewrites, splits and merges concepts."""
from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

from test_okf_v4_phase_a_b import fixture, migrate_applied, put_json, refresh_scan_for_fixture, prepare_repaired

V4=Path(__file__).resolve().parents[1]/"flow/okf/v4"
sys.path.insert(0,str(V4))
from refine_b import apply_quality
from phase_b_contract import checked_b
from prepare_merges import prepare as prepare_merges
from apply_merges import merge
from phase_a_contract import checked_phase_a


def two_items(root: Path, *, same_concept: bool) -> None:
    doc=root/"okf-batched/state-v3/docs/example"
    group=json.loads((doc/"group.json").read_text())
    ki={
        "id":"example:k002","normative":True,
        "description":"An independent second statement.",
        "evidence_ranges":[{"doctrine":"doctrines/example.md","start_line":1,"end_line":2}],
    }
    if same_concept:
        group["concepts"][0]["coverage_items"].append(ki)
        repair=doc/"concept-s001-c010-repair.json"
        old=json.loads(repair.read_text())
        old["documented_item_ids"].append(ki["id"])
        put_json(repair,old)
    else:
        old_path="doctrines/example/organization/s001-c020.md"
        content=root/"okf-batched-generated-v3"/old_path
        content.write_text(
            "---\ntitle: Aufgabenverteilung\n---\n"
            "# Aufgabenverteilung\nÜbertragung und Abstimmung verschiedener Aufgaben.\n",
            encoding="utf-8",
        )
        group["concepts"].append({
            "id":"s001-c020","title":"Aufgabenverteilung","path":old_path,
            "coverage_items":[ki],
            "evidence_ranges":[{"source_path":"doctrines/example.md",
                                 "start_line":1,"end_line":2}],
        })
        put_json(doc/"concept-s001-c020-repair.json",{
            "concept_id":"s001-c020","path":old_path,"status":"repaired",
            "remaining_item_ids":[],"remaining_warnings":[],
            "documented_item_ids":["example:k002"],
        })
    group["total_items"]=2
    put_json(doc/"group.json",group)
    coverage=json.loads((doc/"coverage.json").read_text())
    coverage["expected_normative_items"]=2
    coverage["documented_normative_items"]=2
    put_json(doc/"coverage.json",coverage)
    refresh_scan_for_fixture(root, "example")


def inputs(root: Path):
    tasks=prepare_repaired(root)
    for item in tasks["concepts"]:
        put_json(root/f"okf-v4/state-b/summaries/{item['key']}.json",{
            "id":item["id"],"summary":"Fachlich fundierte Zusammenfassung der Aufgaben und ihrer Koordination.",
            "tags":["Koordination"],
        })
        put_json(root/f"okf-v4/state-b/reviews/{item['key']}.json",{
            "action":"keep",
            "reason":"Das Konzept ist fachlich korrekt und vollständig.",
            "parts":[],
        })
    return tasks


def markdown(title: str) -> str:
    return (f"---\ntype: concept\ntitle: {title}\n---\n# {title}\n"
            "Beschreibt die fachlichen Anforderungen, ihre Bedingungen "
            "und die Zuordnung der notwendigen Teilaufgaben im Detail.\n")


def test_review_can_split_without_losing_any_source_item(tmp_path):
    fixture(tmp_path)
    two_items(tmp_path,same_concept=True)
    migrate_applied(tmp_path)
    tasks=inputs(tmp_path)
    item=tasks["concepts"][0]
    put_json(tmp_path/f"okf-v4/state-b/reviews/{item['key']}.json",{
        "action":"split",
        "reason":"Zwei eigenständige Aussagen brauchen getrennte Konzepte.",
        "parts":[{
            "title":title,"type":"concept","body":markdown(title).split("---\n",2)[2],
            "knowledge_item_ids":[kid],
            "summary":"Die fachlichen Anforderungen sind hier vollständig beschrieben.",
            "tags":["Koordination"],
        } for title,kid in (
            ("Zusammenarbeit und Aufgaben","example:k001"),
            ("Zusatzaufgaben","example:k002"),
        )],
    })
    result=apply_quality(tmp_path,phase_a="okf-v4/b-source-repaired",
                         state="okf-v4/state-b",tasks=tasks,
                         destination="okf-v4/b-reviewed")
    assert result["split_children"]==1
    _,catalog,_=checked_b(tmp_path,root="okf-v4/b-reviewed",stage="B-draft")
    assert {kid for c in catalog["concepts"] for kid in c["knowledge_item_ids"]}=={
        "example:k001","example:k002"
    }
    assert len(catalog["concepts"])==2
    assert not list((tmp_path/"okf-v4/b-reviewed").rglob("index.md"))
    _,original,_=checked_phase_a(tmp_path)
    assert len(original["concepts"])==1


def test_review_rejects_split_that_duplicates_source_items(tmp_path):
    fixture(tmp_path)
    two_items(tmp_path,same_concept=True)
    migrate_applied(tmp_path)
    tasks=inputs(tmp_path)
    item=tasks["concepts"][0]
    put_json(tmp_path/f"okf-v4/state-b/reviews/{item['key']}.json",{
        "action":"split","reason":"Separate the claims.",
        "parts":[{
            "title":title,"type":"concept","body":markdown(title).split("---\n",2)[2],
            "knowledge_item_ids":["example:k001"],
            "summary":"Die Aussage wird präzise und ausführlich dargestellt.",
            "tags":["Koordination"],
        } for title in ("Zusammenarbeit und Aufgaben","Zusatzaufgaben")],
    })
    with pytest.raises(ValueError,match="lost or duplicated"):
        apply_quality(tmp_path,phase_a="okf-v4/b-source-repaired",
                      state="okf-v4/state-b",tasks=tasks,
                      destination="okf-v4/b-reviewed")
    assert not (tmp_path/"okf-v4/b-reviewed").exists()


def test_merge_redirects_removed_concept_and_preserves_both_items(tmp_path):
    fixture(tmp_path)
    two_items(tmp_path,same_concept=False)
    migrate_applied(tmp_path)
    tasks=inputs(tmp_path)
    apply_quality(tmp_path,phase_a="okf-v4/b-source-repaired",
                  state="okf-v4/state-b",tasks=tasks,
                  destination="okf-v4/b-reviewed")
    groups=prepare_merges(tmp_path)
    assert len(groups["groups"])==1
    group=groups["groups"][0]
    ids=[c["id"] for c in group["members"]]
    assert len(ids)==2
    put_json(tmp_path/f"okf-v4/state-b/merges/{group['key']}.json",{
        "group_key":group["key"],"action":"merge",
        "reason":"Die Aussagen sind semantisch eng miteinander verknüpft.",
        "member_ids":ids,
        "title":"Zusammenarbeit und Aufgaben",
        "type":"concept","body":markdown("Zusammenarbeit und Aufgaben").split("---\n",2)[2],
        "summary":"Das zusammengeführte Konzept beschreibt sämtliche Teilaufgaben.",
        "tags":["Koordination"],
    })
    result=merge(tmp_path,groups=groups)
    assert result["removed_concepts"]==1
    _,catalog,_=checked_b(tmp_path,root="okf-v4/b-merged",stage="B-merged")
    assert len(catalog["concepts"])==1
    assert set(catalog["concepts"][0]["knowledge_item_ids"])=={
        "example:k001","example:k002"
    }
    assert catalog["aliases"][ids[1]]==ids[0]
    assert len(catalog["retired_paths"])==1
    _,original,_=checked_phase_a(tmp_path)
    assert len(original["concepts"])==2



@pytest.mark.parametrize("raw", [
    "---\ntitle: Beispiel\n---\n# Beispiel\n"
    "Ein erklärender Text zur Umsetzung eines Konzepts und zu dessen Anforderungen.\n",
    "---\ntype: \ntitle: Beispiel\n---\n# Beispiel\n"
    "Ein erklärender Text zur Umsetzung eines Konzepts und zu dessen Anforderungen.\n",
    "---\ntype: concept\ntitle: Beispiel\n# Beispiel\n"
    "Ein erklärender Text zur Umsetzung eines Konzepts und zu dessen Anforderungen.\n",
])
def test_replacement_rejects_missing_type_or_unclosed_frontmatter(raw):
    from refine_b import markdown
    with pytest.raises(ValueError,match="frontmatter|type|delimiter"):
        markdown("Beispiel",raw)


def test_replacement_accepts_valid_okf_frontmatter():
    from refine_b import markdown
    document=(
        "---\ntype: concept\ntitle: Beispiel\n---\n"
        "# Beispiel\nEine ausführliche Erklärung dieses Konzepts "
        "und seiner fachlichen Bedingungen.\n"
    )
    assert markdown("Beispiel",document)==document.encode("utf-8")



@pytest.mark.parametrize("scalar", [
    "concept",
    '"concept"',
    "'concept'",
    "concept # document kind",
])
def test_replacement_accepts_valid_yaml_type_spellings(scalar):
    from refine_b import markdown
    body=(
        f"---\ntype: {scalar}\ntitle: Beispiel\n---\n"
        "# Beispiel\nEin vollständiger fachlicher Text mit der präzisen "
        "Beschreibung der zugehörigen Anforderungen.\n"
    )
    assert markdown("Beispiel", body)==body.encode("utf-8")


@pytest.mark.parametrize("scalar", [
    "null", "~", "true", "false", "123", "[]", "{}",
    '""', "''", "  # missing value",
])
def test_replacement_rejects_yaml_type_that_is_not_a_nonempty_string(scalar):
    from refine_b import markdown
    body=(
        f"---\ntype: {scalar}\ntitle: Beispiel\n---\n"
        "# Beispiel\nEin vollständiger fachlicher Text mit der präzisen "
        "Beschreibung der zugehörigen Anforderungen.\n"
    )
    with pytest.raises(ValueError, match="type"):
        markdown("Beispiel", body)


def test_replacement_rejects_duplicate_yaml_fields():
    from refine_b import markdown
    body=(
        "---\ntype: concept\ntitle: Beispiel\n"
        "type: autre\ntitle: Beispiel\n---\n"
        "# Beispiel\nDieser Abschnitt enthält eine hinreichend lange "
        "fachliche Beschreibung für die vollständige Prüfung.\n"
    )
    with pytest.raises(ValueError, match="Duplicate"):
        markdown("Beispiel", body)


def test_structured_renderer_escapes_yaml_sensitive_title_and_type():
    import yaml
    from refine_b import render_replacement
    title = 'Title: "quoted" # comment'
    raw = render_replacement(title, {"type": "true", "body": "# Heading\nA complete source-grounded explanation of the conditions and obligations.\n"})
    metadata = yaml.safe_load(raw.decode().split("---\n", 2)[1])
    assert metadata == {"type": "true", "title": title}


def test_migration_accepts_exact_checkpoint_key_but_not_unrelated_identity():
    from migrate_quality_reviews import convert
    task = {"id":"example:concept", "key":"example--concept--abcdef", "title":"Title", "knowledge_items":[]}
    old = {"id":task["key"], "action":"keep", "reason":"The original is accurate.", "parts":[]}
    assert convert(old, task) == {k:v for k,v in old.items() if k != "id"}
    with pytest.raises(ValueError, match="neither"):
        convert({**old, "id":"different"}, task)


def test_migration_preserves_valid_markdown_and_quarantines_only_invalid(tmp_path):
    from migrate_quality_reviews import migrate
    fixture(tmp_path)
    two_items(tmp_path, same_concept=False)
    migrate_applied(tmp_path)
    tasks = inputs(tmp_path)
    put_json(tmp_path/"okf-v4/state-b/inventory-tasks.json", tasks)
    first, second = tasks["concepts"]
    first_path = tmp_path/f"okf-v4/state-b/reviews/{first['key']}.json"
    second_path = tmp_path/f"okf-v4/state-b/reviews/{second['key']}.json"
    old = {"id":first["key"], "action":"rewrite", "reason":"Clarifies the existing source claim.",
           "parts":[{"title":first["title"], "markdown":markdown(first["title"]),
                     "knowledge_item_ids":[ki["id"] for ki in first["knowledge_items"]],
                     "summary":"A precise description of the source requirements.",
                     "tags":["Coordination"]}]}
    put_json(first_path, old)
    put_json(second_path, {**old,"id":"unrelated"})
    first_bytes, second_bytes = first_path.read_bytes(), second_path.read_bytes()
    dry = migrate(tmp_path)
    assert (dry["migratable"], dry["invalid"]) == (1,1)
    assert first_path.read_bytes() == first_bytes and second_path.read_bytes() == second_bytes
    result = migrate(tmp_path, apply=True)
    converted = json.loads(first_path.read_text())
    assert "id" not in converted and converted["parts"][0]["type"] == "concept"
    assert converted["parts"][0]["body"] == markdown(first["title"]).split("---\n",2)[2]
    assert not second_path.exists()
    backup = Path(result["backup"])
    assert (backup/first_path.name).read_bytes() == first_bytes
    assert (backup/second_path.name).read_bytes() == second_bytes
    assert migrate(tmp_path)["unchanged"] == 1
