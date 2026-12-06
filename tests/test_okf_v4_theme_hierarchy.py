"""Bounded theme hierarchy, exact membership and English publication."""
from copy import deepcopy
import json
from pathlib import Path
import posixpath
import re
import sys

import pytest

V4 = Path(__file__).resolve().parents[1] / "flow/okf/v4"
sys.path.insert(0, str(V4))
from theme_hierarchy import (
    MAX_INDEX_ENTRIES, balanced_sizes, collect_themes, layout,
    prepare_from_inventory, read_hierarchy, validate_groups,
)
from publish_indexes import render


def corpus(count):
    concepts = []
    for i in range(count):
        ident = f"doc:c{i:05}"
        concepts.append({
            "id": ident, "path": f"doctrines/doc/operations/concept-{i:05}.md",
            "title": f"Operations concept {i:05}",
            "summary": "Source-grounded explanation of operational responsibilities.",
            "tags": [f"Theme {i:05}", "Shared operations"],
            "document_id": "doc", "knowledge_item_ids": [f"doc:ki{i:05}"],
            "source_path": "sources/doc.md",
        })
    catalog = {"documents": [{"id": "doc"}], "concepts": concepts}
    return catalog, {c["id"]: {"summary": c["summary"], "tags": c["tags"]} for c in concepts}


def proposals(tasks):
    """Stand-in for LLM partitions, not a production grouping algorithm."""
    result = []
    for task in tasks["tasks"]:
        ids = [t["id"] for t in task["themes"]]
        groups = []
        offset = 0
        for size in balanced_sizes(len(ids), 80):
            groups.append({"title": f"Operational area {len(result):03}-{len(groups):03}",
                           "theme_ids": ids[offset:offset+size]})
            offset += size
        result.append({"groups": groups})
    return result


def write_decisions(root, tasks, decisions):
    folder = root / "state-c/theme-groups"
    folder.mkdir(parents=True, exist_ok=True)
    for task, decision in zip(tasks["tasks"], decisions):
        (folder / f"{task['key']}.json").write_text(json.dumps(decision), encoding="utf-8")


@pytest.mark.parametrize("count", [1, 79, 80, 160, 2000])
def test_capacity_driven_layout_and_reachability(tmp_path, count):
    catalog, summaries = corpus(count)
    inventory = catalog["concepts"]
    tasks = prepare_from_inventory(inventory)
    themes = collect_themes(inventory)
    assert len(themes) == count + 1
    assert tasks == prepare_from_inventory(list(reversed(inventory)))
    assert all(len(t["themes"]) <= 160 for t in tasks["tasks"])
    if len(themes) > 80:
        assert {t["id"] for task in tasks["tasks"] for t in task["themes"]} == set(themes)
        assert sum(len(t["themes"]) for t in tasks["tasks"]) == len(themes)
    else:
        assert not tasks["tasks"]
    decisions = proposals(tasks)
    write_decisions(tmp_path, tasks, decisions)
    groups = read_hierarchy(tmp_path, inventory, tasks, "state-c")
    paths, folders = layout(themes, groups)
    assert set(paths) == set(themes)
    assert len(set(paths.values())) == len(themes)
    assert all(5 <= len(folder["theme_ids"]) <= 80 for folder in folders)
    assert bool(folders) == (len(themes) > 80)
    if count == 2000:
        assert 25 <= len(folders) <= 45
    artifacts, report = render(catalog, [], summaries, groups)
    assert report["theme_count"] == len(themes)
    assert report["theme_folder_count"] == len(folders)
    assert report["max_index_entries"] <= MAX_INDEX_ENTRIES
    assert set(paths.values()) <= set(artifacts)
    assert b"# OKF" in artifacts["index.md"]
    assert b"Knowledge overview" in artifacts["index.md"]
    assert b"Doctrines" in artifacts["index.md"]
    assert b"Themes" in artifacts["index.md"]
    assert not any(path.startswith("themen/") for path in artifacts)
    assert all(len(re.findall(rb"^- \\[", raw, re.M)) <= MAX_INDEX_ENTRIES
               for path, raw in artifacts.items() if path.endswith(".md"))
    if count > 80:
        # Even one tag shared by all concepts must not create an oversized page.
        assert any("/_pages/" in path for path in artifacts)
    # Verify exact original theme membership through pagination if necessary.
    concept_paths = {c["path"] for c in inventory}
    def descendants(path):
        result = set()
        for target in re.findall(rb"^- .*?\\]\\(([^)]+)\\)", artifacts[path], re.M):
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(path), target.decode()))
            if resolved in concept_paths:
                result.add(resolved)
            else:
                result.update(descendants(resolved))
        return result
    for ident, path in paths.items():
        assert descendants(path) == {m["path"] for m in themes[ident]["members"]}


def test_group_validator_rejects_small_oversized_missing_and_duplicate_groups():
    catalog, _ = corpus(100)
    task = prepare_from_inventory(catalog["concepts"])["tasks"][0]
    good = proposals({"tasks": [task]})[0]
    assert validate_groups(good, task) == good["groups"]
    small = deepcopy(good)
    ids = small["groups"][0]["theme_ids"]
    small["groups"][1]["theme_ids"].extend(ids[4:])
    del ids[4:]
    with pytest.raises(ValueError, match="5..80 themes"):
        validate_groups(small, task)
    missing = deepcopy(good)
    missing["groups"][0]["theme_ids"].pop()
    with pytest.raises(ValueError, match="missing="):
        validate_groups(missing, task)
    duplicate = deepcopy(good)
    duplicate["groups"][0]["theme_ids"][0] = duplicate["groups"][1]["theme_ids"][0]
    with pytest.raises(ValueError, match="duplicate="):
        validate_groups(duplicate, task)
    oversized = deepcopy(good)
    ids = oversized["groups"][1]["theme_ids"]
    oversized["groups"][0]["theme_ids"].extend(ids[:40])
    del ids[:40]
    with pytest.raises(ValueError, match="5..80 themes"):
        validate_groups(oversized, task)
    invalid = deepcopy(good)
    invalid["groups"][0]["theme_ids"][0] = "unknown"
    with pytest.raises(ValueError, match="unknown="):
        validate_groups(invalid, task)


def test_publisher_requires_current_complete_theme_checkpoints(tmp_path):
    catalog, _ = corpus(100)
    inventory = catalog["concepts"]
    tasks = prepare_from_inventory(inventory)
    with pytest.raises(ValueError, match="Required file missing"):
        read_hierarchy(tmp_path, inventory, tasks, "state-c")
    invalid = deepcopy(tasks)
    invalid["theme_count"] += 1
    with pytest.raises(ValueError, match="differ from"):
        read_hierarchy(tmp_path, inventory, invalid, "state-c")
    with pytest.raises(ValueError, match="requires classified"):
        layout(collect_themes(inventory), None)


def test_equal_group_names_are_combined_only_when_capacity_allows():
    catalog, _ = corpus(99)
    themes = collect_themes(catalog["concepts"])
    ids = sorted(themes)
    groups = [{"title": "Operations", "theme_ids": ids[:40]},
              {"title": "Operations", "theme_ids": ids[40:70]},
              {"title": "Operations", "theme_ids": ids[70:]}]
    paths, folders = layout(themes, groups)
    assert len(folders) == 2
    assert sorted(len(f["theme_ids"]) for f in folders) == [30, 70]
    assert len(paths) == 100
