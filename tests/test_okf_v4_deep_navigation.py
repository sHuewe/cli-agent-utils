"""Regression coverage for actual hierarchical Phase C decisions and rendering."""
from copy import deepcopy
import json
from pathlib import Path, PureWindowsPath
import posixpath
import re
import sys

import pytest

V4 = Path(__file__).resolve().parents[1] / "flow/okf/v4"
sys.path.insert(0, str(V4))
from navigation_tree import (
    BRANCH_MAX, LEAF_MAX, LEAF_MIN, TREE_BATCH, TREE_EXAMPLES,
    MAX_THEME_RELATIVE_PATH, MAX_FOLDER_COMPONENT, MAX_THEME_STEM,
    navigation_layout, prepare_navigation,
    prepare_trees, read_navigation, read_trees, refined_nodes,
    validate_descriptions, validate_refinement, validate_tree,
)
from theme_hierarchy import balanced_sizes, collect_themes
from publish_indexes import render

DESCRIPTION = "Covers operational planning, responsibilities and coordination."


def corpus(count):
    concepts = []
    for i in range(count):
        ident = f"doc:c{i:05}"
        concepts.append({
            "id": ident, "path": f"doctrines/doc/operations/concept-{i:05}.md",
            "title": f"Operational concept {i:05}",
            "summary": f"Responsibilities and coordination for operational topic {i:05}.",
            "tags": [f"Theme {i:05}", "Shared operations"],
            "document_id": "doc", "knowledge_item_ids": [f"doc:ki{i:05}"],
            "source_path": "sources/doc.md",
        })
    return {"documents": [{"id": "doc"}], "concepts": concepts}


def legacy_groups(themes, capacity=60):
    if len(themes) <= 80:
        return []
    ids = sorted(themes)
    offset = 0
    groups = []
    for size in balanced_sizes(len(ids), capacity):
        groups.append({"title": f"Operational area {len(groups):03}",
                       "theme_ids": ids[offset:offset+size]})
        offset += size
    return groups


def refinement(task):
    groups = []
    ids = [row["id"] for row in task["themes"]]
    if task["min_groups"]:
        offset = 0
        for size in balanced_sizes(len(ids), LEAF_MAX):
            groups.append({"title": f"Subarea {len(groups)+1}", "description": DESCRIPTION,
                           "theme_ids": ids[offset:offset+size]})
            offset += size
    return {"description": DESCRIPTION, "groups": groups}


def tree(task):
    """Stand-in for LLM output, including a second semantic level when needed."""
    ids = [node["id"] for node in task["nodes"]]
    groups = []
    while len(ids) > task["max_roots"]:
        offset = 0
        parents = []
        # At least two children per group, balanced so no singleton is left.
        for size in balanced_sizes(len(ids), BRANCH_MAX):
            ident = f"g{len(groups)+1}"
            groups.append({"id": ident, "title": f"Subject area {ident}",
                           "description": DESCRIPTION, "children": ids[offset:offset+size]})
            parents.append(ident)
            offset += size
        ids = parents
    return {"roots": ids, "groups": groups}


def put(root, folder, task, decision):
    path = root / "state-c" / folder / (task["key"] + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(decision), encoding="utf-8")


def complete(root, inventory, groups):
    plan = prepare_navigation(inventory, groups)
    for task in plan["refinements"]:
        put(root, "navigation-refinements", task, refinement(task))
    for task in plan["descriptions"]:
        put(root, "navigation-descriptions", task, {"descriptions": [
            {"id": row["id"], "description": DESCRIPTION} for row in task["items"]
        ]})
    themes = collect_themes(inventory)
    nodes = refined_nodes(root, "state-c", plan)
    parents = prepare_trees(nodes, themes)
    for task in parents["tasks"]:
        put(root, "navigation-parents", task, tree(task))
    nodes = read_trees(root, "state-c", "navigation-parents", nodes, parents)
    top = prepare_trees(nodes, themes)
    for task in top["tasks"]:
        put(root, "navigation-roots", task, tree(task))
    navigation = read_navigation(root, "state-c", inventory, groups, plan, parents, top)
    return plan, parents, top, navigation


@pytest.mark.parametrize("count,capacity", [(1, 60), (23, 60), (24, 60), (79, 60),
                                            (100, 60), (2000, 60), (2000, 20)])
def test_semantic_tree_and_descriptions(tmp_path, count, capacity):
    catalog = corpus(count)
    inventory = catalog["concepts"]
    themes = collect_themes(inventory)
    groups = legacy_groups(themes, capacity)
    original = deepcopy(groups)
    plan, parents, top, navigation = complete(tmp_path, inventory, groups)
    assert groups == original
    assert prepare_navigation(list(reversed(inventory)), groups) == plan
    paths, folders = navigation_layout(themes, navigation)
    assert set(paths) == set(themes)
    assert len(set(paths.values())) == len(themes)
    assert all(LEAF_MIN <= len(f["theme_ids"]) <= LEAF_MAX
               for f in folders if f["theme_ids"])
    assert all(sum(c["parent"] == f["path"] for c in folders) <= BRANCH_MAX for f in folders)
    assert bool(folders) == (len(themes) > LEAF_MAX)
    if count == 2000:
        assert len([f for f in folders if f["parent"] == "themes"]) <= BRANCH_MAX
        assert max(f["path"].count("/") for f in folders) >= 2
        assert parents["tasks"]
    summaries = {c["id"]: {"summary": c["summary"], "tags": c["tags"]} for c in inventory}
    artifacts, report = render(catalog, [], summaries, groups, navigation)
    assert report["theme_count"] == len(themes)
    assert report["max_index_entries"] <= 80
    assert report["theme_root_entries"] <= (BRANCH_MAX if folders else LEAF_MAX)
    assert report["theme_depth"] == max((f["path"].count("/") for f in folders), default=0)
    root = artifacts["themes/index.md"].decode()
    assert "_pages/" not in root
    assert "Covers" in root
    assert not re.search(r" – \d+ (themes|concepts|documents)\b", root)
    for folder in folders:
        page = artifacts[folder["path"] + "/index.md"].decode()
        assert folder["description"] in page
        assert "_pages/" not in page
    assert "Responsibilities and coordination" in artifacts[paths["theme-00000"]].decode()
    if count > 1:
        assert DESCRIPTION in artifacts[paths["shared-operations"]].decode()
        assert DESCRIPTION in artifacts["doctrines/index.md"].decode()
    # Resolve all actual Markdown navigation links, including paginated topics.
    concepts = {c["path"] for c in inventory}
    def descendants(path):
        result = set()
        for target in re.findall(rb"^- .*?\]\(([^)]+)\)", artifacts[path], re.M):
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(path), target.decode()))
            if resolved in concepts:
                result.add(resolved)
            else:
                result.update(descendants(resolved))
        return result
    for key, path in paths.items():
        assert descendants(path) == {m["path"] for m in themes[key]["members"]}
    assert descendants("themes/index.md") == concepts


def test_reject_invalid_refinement_and_descriptions():
    catalog = corpus(45)
    plan = prepare_navigation(catalog["concepts"], [])
    task = plan["refinements"][0]
    good = refinement(task)
    validate_refinement(good, task)
    bad = deepcopy(good)
    bad["groups"][0]["theme_ids"][0] = bad["groups"][1]["theme_ids"][0]
    with pytest.raises(ValueError, match="partition mismatch"):
        validate_refinement(bad, task)
    bad = deepcopy(good)
    bad["groups"][0]["theme_ids"] = bad["groups"][0]["theme_ids"][:4]
    with pytest.raises(ValueError, match="Subgroup must contain"):
        validate_refinement(bad, task)
    bad = deepcopy(good)
    bad["description"] = "4 Concepts"
    with pytest.raises(ValueError, match="informative"):
        validate_refinement(bad, task)
    describe = plan["descriptions"][0]
    good_descriptions = {"descriptions": [{"id": item["id"], "description": DESCRIPTION}
                                          for item in describe["items"]]}
    validate_descriptions(good_descriptions, describe)
    good_descriptions["descriptions"].pop()
    with pytest.raises(ValueError, match="missing="):
        validate_descriptions(good_descriptions, describe)


def test_tree_rejects_cycles_duplicate_leaf_unknown_and_wide_root():
    task = {"nodes": [{"id": f"n-{i}"} for i in range(25)],
            "max_roots": 4, "max_children": 12, "max_depth": 3}
    good = tree(task)
    validate_tree(good, task)
    for replacement, message in [("g1", "cyclic"), ("unknown", "Unknown"), ("n-10", "Repeated")]:
        bad = deepcopy(good)
        bad["groups"][0]["children"][0] = replacement
        # Choose a duplicate that is not already the replaced first child.
        with pytest.raises(ValueError, match=message):
            validate_tree(bad, task)
    bad = deepcopy(good)
    bad["roots"] = ["n-0"]
    with pytest.raises(ValueError, match="Roots must"):
        validate_tree(bad, task)
    bad = deepcopy(good)
    bad["groups"][0]["children"] = [f"n-{i}" for i in range(13)]
    with pytest.raises(ValueError, match="2..12"):
        validate_tree(bad, task)


def test_stale_navigation_and_missing_checkpoint_fail(tmp_path):
    catalog = corpus(100)
    inventory = catalog["concepts"]
    groups = legacy_groups(collect_themes(inventory))
    plan, parents, top, _ = complete(tmp_path, inventory, groups)
    stale = deepcopy(plan)
    stale["seeds"][0]["title"] = "Changed"
    with pytest.raises(ValueError, match="Navigation tasks differ"):
        read_navigation(tmp_path, "state-c", inventory, groups, stale, parents, top)
    path = tmp_path / "state-c/navigation-refinements" / (plan["refinements"][0]["key"] + ".json")
    path.unlink()
    with pytest.raises(ValueError, match="Required file missing"):
        read_navigation(tmp_path, "state-c", inventory, groups, plan, parents, top)


@pytest.mark.parametrize("count", [13, 24, 25, 79, 120, 121, 400])
def test_parent_and_root_model_requests_are_bounded(tmp_path, count):
    # Synthetic existing folders with lengthy descriptions and many possible
    # example titles; no concept or refinement checkpoint is regenerated.
    themes = {f"tag-{i}-{j}": {"title": f"Operational subject {i}-{j} " + "x" * 75}
              for i in range(count) for j in range(8)}
    nodes = [{"id": f"n-{i}", "title": f"Subject area {i}",
              "description": DESCRIPTION + " " + "Detailed responsibilities. " * 10,
              "theme_ids": [f"tag-{i}-{j}" for j in range(8)]}
             for i in range(count)]
    for folder in ("navigation-parents", "navigation-roots"):
        tasks = prepare_trees(nodes, themes)
        if len(nodes) > BRANCH_MAX:
            assert len(tasks["tasks"]) >= (len(nodes) + 23) // 24
            assert sum(len(t["nodes"]) for t in tasks["tasks"]) == len(nodes)
            assert {r["id"] for t in tasks["tasks"] for r in t["nodes"]} == {n["id"] for n in nodes}
        assert TREE_BATCH == 24
        assert TREE_EXAMPLES == 3
        assert all(len(t["nodes"]) <= 24 for t in tasks["tasks"])
        assert all(len(r["examples"]) <= 3 for t in tasks["tasks"] for r in t["nodes"])
        for task in tasks["tasks"]:
            decision = tree(task)
            validate_tree(decision, task)
            put(tmp_path, folder, task, decision)
        nodes = read_trees(tmp_path, "state-c", folder, nodes, tasks)
    assert len(nodes) <= BRANCH_MAX


def test_deep_long_paths_are_portable_without_changing_tree_or_titles():
    catalog = corpus(45)
    inventory = catalog["concepts"]
    # Preserve distinct canonical keys with a long common prefix.
    for i, concept in enumerate(inventory):
        concept["tags"] = [f"Planning processes and combat operational time management {i:03}"]
    themes = collect_themes(inventory)
    ids = sorted(themes)
    assert len(ids) == 45
    def leaf(i):
        return {"id": f"leaf-{i}", "title": f"Time management and time constraints branch {i}",
                "description": DESCRIPTION, "theme_ids": ids[i*5:(i+1)*5]}
    # Eight nested parents with two children each, ending in a leaf.
    node = leaf(8)
    for i in reversed(range(8)):
        node = {"id": f"parent-{i}", "title": f"Planning modes and time management level {i}",
                "description": DESCRIPTION, "children": [leaf(i), node]}
    navigation = {"nodes": [node], "descriptions": {}}
    paths, folders = navigation_layout(themes, navigation)
    assert len(set(paths.values())) == len(themes)
    assert set(paths) == set(themes)
    assert max(f["path"].count("/") for f in folders) == 9
    assert max(map(len, paths.values())) <= MAX_THEME_RELATIVE_PATH
    assert all(len(part) <= MAX_FOLDER_COMPONENT
               for f in folders for part in f["path"].split("/")[1:])
    assert all(len(Path(path).stem) <= MAX_THEME_STEM for path in paths.values())
    assert len({f["path"].casefold() for f in folders}) == len(folders)
    reversed_tree = deepcopy(navigation)
    def reverse(node):
        if "children" in node:
            node["children"].reverse()
            for child in node["children"]:
                reverse(child)
        else:
            node["theme_ids"].reverse()
    reverse(reversed_tree["nodes"][0])
    assert navigation_layout(themes, reversed_tree)[0] == paths

    summaries = {c["id"]: {"summary": c["summary"], "tags": c["tags"]} for c in inventory}
    artifacts, report = render(catalog, [], summaries, [], navigation)
    assert report["theme_depth"] == 9
    assert report["max_theme_path_length"] <= MAX_THEME_RELATIVE_PATH
    stage = PureWindowsPath(r"C:\dev\git\taran-ai\doctrines\okf-v4\.phase-c-stage-ccg82xq8")
    for path in artifacts:
        if path.startswith("themes/"):
            full = stage.joinpath(*path.split("/"))
            assert len(str(full)) < 260
            assert len(str(full.parent)) < 248
    for folder in folders:
        page = artifacts[folder["path"] + "/index.md"].decode()
        assert "# " + folder["title"] in page
    for key, path in paths.items():
        page = artifacts[path].decode()
        assert "# " + themes[key]["title"] in page
        target = themes[key]["members"][0]["path"]
        assert posixpath.relpath(target, posixpath.dirname(path)) in page


def test_compact_paths_disambiguate_long_common_prefix_and_keep_short_names():
    catalog = corpus(3)
    for i, concept in enumerate(catalog["concepts"]):
        concept["tags"] = ["Operations" if i == 0 else
                           f"Planning processes with very long identical shared prefix {i}"]
    themes = collect_themes(catalog["concepts"])
    paths, folders = navigation_layout(themes, {"nodes": [], "descriptions": {}})
    assert not folders
    assert paths["operations"] == "themes/operations.md"
    assert len(set(paths.values())) == 3
    assert all(len(Path(path).stem) <= MAX_THEME_STEM for path in paths.values())


def test_compact_reserved_style_slug_and_duplicate_leaf_ids():
    from navigation_tree import _compact_component
    from migrate_v3 import theme_slug
    key = theme_slug("管理")
    name = _compact_component(key, key, 16, set())
    assert len(name) <= 16
    assert theme_slug(name) == name
    catalog = corpus(5)
    themes = collect_themes(catalog["concepts"])
    ids = sorted(themes)
    node = {"id": "leaf", "title": "Operations", "description": DESCRIPTION,
            "theme_ids": ids + [ids[0]]}
    with pytest.raises(ValueError, match="duplicate theme"):
        navigation_layout(themes, {"nodes": [node], "descriptions": {}})


def test_non_latin_folder_title_is_preserved_in_compact_layout():
    catalog = corpus(5)
    themes = collect_themes(catalog["concepts"])
    node = {"id": "nonlatin-folder", "title": "指揮統制",
            "description": DESCRIPTION, "theme_ids": sorted(themes)}
    navigation = {"nodes": [node], "descriptions": {}}
    paths, folders = navigation_layout(themes, navigation)
    assert set(paths) == set(themes)
    assert len(folders[0]["path"].split("/")[-1]) <= MAX_FOLDER_COMPONENT
    summaries = {c["id"]: {"summary": c["summary"], "tags": c["tags"]} for c in catalog["concepts"]}
    artifacts, _ = render(catalog, [], summaries, [], navigation)
    assert "# 指揮統制" in artifacts[folders[0]["path"] + "/index.md"].decode("utf-8")


def test_deep_pagination_directory_path_respects_budget():
    from navigation_tree import THEME_TAIL_BUDGET, PAGE_DIR, PAGE_DIGEST_LENGTH, PAGE_DIRECTORY_SUFFIX
    assert THEME_TAIL_BUDGET >= len(f"/{PAGE_DIR}/") + PAGE_DIGEST_LENGTH + len(PAGE_DIRECTORY_SUFFIX)
    # 6,401 concepts force 81 pagination pages, so the directory page is
    # itself paginated. Put this common tag at the deepest (eighth) level.
    catalog = corpus(6401)
    inventory = catalog["concepts"]
    for i, concept in enumerate(inventory):
        concept["tags"] = ["Shared operations"] + (
            [f"Planning processes and coordination topic {i:03}"] if i < 39 else []
        )
    themes = collect_themes(inventory)
    ids = sorted(themes)
    assert len(ids) == 40
    assert ids[-1] == "shared-operations"

    def leaf(i):
        return {"id": f"leaf-{i}", "title": f"Time management and operational coordination branch {i}",
                "description": DESCRIPTION, "theme_ids": ids[i*5:(i+1)*5]}

    node = leaf(7)
    for i in reversed(range(7)):
        node = {"id": f"parent-{i}", "title": f"Planning modes and time management level {i}",
                "description": DESCRIPTION, "children": [leaf(i), node]}
    navigation = {"nodes": [node], "descriptions": {}}
    paths, _ = navigation_layout(themes, navigation)
    summaries = {c["id"]: {"summary": c["summary"], "tags": c["tags"]} for c in inventory}
    artifacts, report = render(catalog, [], summaries, [], navigation)
    assert report["theme_depth"] == 8
    assert report["max_theme_path_length"] <= MAX_THEME_RELATIVE_PATH
    parent = posixpath.dirname(paths["shared-operations"])
    directory_pages = [p for p in artifacts if p.startswith(parent + "/_pages/")
                       and p.endswith(PAGE_DIRECTORY_SUFFIX)]
    assert len(directory_pages) == 1
    assert all(len(p) <= MAX_THEME_RELATIVE_PATH for p in artifacts if p.startswith("themes/"))
    assert not any("/_pages/_pages/" in p for p in artifacts)
    expected = {c["path"] for c in inventory}
    def descendants(path):
        result = set()
        for target in re.findall(rb"^- .*?\]\(([^)]+)\)", artifacts[path], re.M):
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(path), target.decode()))
            if resolved in expected:
                result.add(resolved)
            else:
                result.update(descendants(resolved))
        return result
    assert descendants(paths["shared-operations"]) == expected
