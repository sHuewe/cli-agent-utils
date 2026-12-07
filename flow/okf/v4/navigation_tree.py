"""Build a semantic navigation tree from certified B and existing C groups.

The original theme partition is a reusable seed, never a new primary concept.
All new model decisions are bounded, content-addressed and rechecked at publish.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys

from migrate_v3 import safe_path, theme_slug
from theme_hierarchy import balanced_sizes, collect_themes, layout, read_hierarchy

LEAF_MAX = 24
LEAF_MIN = 5
BRANCH_MAX = 12
TREE_BATCH = 24
TREE_DEPTH = 3
TREE_EXAMPLES = 3
DESCRIPTION_BATCH = 20
# Publication-only limits: do not change the model-task contract or identities.
MAX_THEME_RELATIVE_PATH = 150
MAX_FOLDER_COMPONENT = 16
MAX_THEME_STEM = 36
# Reserve the longest generated filename, including pagination directories.
# Keep these constants in sync with the publisher's pagination naming.
PAGE_DIR = "_pages"
PAGE_DIGEST_LENGTH = 20
PAGE_DIRECTORY_SUFFIX = "-directory.md"
THEME_TAIL_BUDGET = max(
    1 + MAX_THEME_STEM + len(".md"),
    len(f"/{PAGE_DIR}/") + PAGE_DIGEST_LENGTH + len(PAGE_DIRECTORY_SUFFIX),
)
VERSION = "okf.navigation.v1"


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True,
                                     separators=(",", ":")).encode("ascii")).hexdigest()


def _task(kind, payload):
    payload = {"contract": VERSION, **payload}
    return {"key": kind + "-" + _hash(payload), **payload}


def _id(title, ids):
    return "n-" + _hash([title, sorted(ids)])[:24]


def _summary(value):
    if (not isinstance(value, str) or not 20 <= len(value.strip()) <= 350
            or not any(c.isalpha() for c in value)
            or re.fullmatch(r"\d+\s+(concepts?|themes?|entries|documents?)\.?", value.strip(), re.I)
            or "\n" in value or "\r" in value):
        raise ValueError("Expected an informative single-line English description (20..350 characters), not a count.")
    return value.strip()


def _title(value):
    if not isinstance(value, str) or not 3 <= len(value.strip()) <= 100:
        raise ValueError("Expected a meaningful English title (3..100 characters).")
    theme_slug(value.strip())
    return value.strip()


def _partition(ids, expected, label):
    counts = Counter(ids)
    missing = sorted(set(expected) - counts.keys())
    unknown = sorted(counts.keys() - set(expected))
    duplicates = sorted(k for k, n in counts.items() if n > 1)
    if missing or unknown or duplicates:
        raise ValueError(f"{label} partition mismatch: missing={missing[:15]!r}; unknown={unknown[:15]!r}; duplicate={duplicates[:15]!r}.")


def _sample(members, limit=5):
    """Deterministic bounded, document-diverse evidence for navigation summaries."""
    remaining = sorted(members, key=lambda x: (x["document_id"], x["id"]))
    selected = []
    docs = set()
    for item in remaining:
        if item["document_id"] not in docs:
            selected.append(item)
            docs.add(item["document_id"])
            if len(selected) == limit:
                break
    if len(selected) < limit:
        chosen = {item["id"] for item in selected}
        selected.extend(item for item in remaining if item["id"] not in chosen)
    return [{"title": item["title"][:120], "summary": item["summary"][:250]}
            for item in selected[:limit]]


def _scope(ident, title, members):
    labels = Counter(tag for item in members for tag in set(item["tags"]))
    return {"id": ident, "title": title, "concept_count": len(members),
            "topics": sorted(labels, key=lambda x: (-labels[x], x.casefold(), x))[:12],
            "examples": _sample(members)}


def description_scopes(inventory, themes):
    scopes = []
    direct = {}
    for key, group in sorted(themes.items()):
        ident = "theme:" + key
        if len(group["members"]) == 1:
            direct[ident] = group["members"][0]["summary"]
        else:
            scopes.append(_scope(ident, group["title"], group["members"]))
    by_path = {}
    for concept in inventory:
        folder = concept["path"].rsplit("/", 1)[0]
        doctrine = "/".join(folder.split("/")[:2])
        for path in {folder, doctrine, "doctrines"}:
            by_path.setdefault(path, []).append(concept)
    for path, members in sorted(by_path.items()):
        ident = "index:" + path + "/index.md"
        if len(members) == 1:
            direct[ident] = members[0]["summary"]
        else:
            title = path.rsplit("/", 1)[-1].replace("-", " ").title()
            scopes.append(_scope(ident, title, members))
    return direct, scopes


def prepare_navigation(inventory, groups):
    themes = collect_themes(inventory)
    _, legacy = layout(themes, groups)
    seeds = [{"title": g["title"], "theme_ids": sorted(g["theme_ids"])}
             for g in legacy]
    # The old flat threshold was 80; deeper navigation now starts at 25.
    if not seeds and len(themes) > LEAF_MAX:
        seeds = [{"title": "Themes", "theme_ids": sorted(themes), "virtual": True}]
    refinements = []
    for seed in seeds:
        ids = seed["theme_ids"]
        seed["id"] = _id(seed["title"], ids)
        rows = [{"id": key, "title": themes[key]["title"],
                 "concept_count": len(themes[key]["members"]),
                 "example": _sample(themes[key]["members"], 1)[0]}
                for key in ids]
        count = len(ids)
        minimum = (count + LEAF_MAX - 1) // LEAF_MAX if count > LEAF_MAX else 0
        maximum = min(count // LEAF_MIN, (count + 11) // 12) if minimum else 0
        refinements.append(_task("refine", {
            "seed_id": seed["id"], "title": seed["title"], "themes": rows,
            "min_groups": minimum, "max_groups": maximum,
            "min_themes": LEAF_MIN, "max_themes": LEAF_MAX,
        }))
    direct, scopes = description_scopes(inventory, themes)
    return {"schema": VERSION, "seeds": seeds, "direct": direct,
            "refinements": refinements,
            "descriptions": [_task("describe", {"items": scopes[i:i+DESCRIPTION_BATCH]})
                             for i in range(0, len(scopes), DESCRIPTION_BATCH)]}


def validate_refinement(output, task):
    if not isinstance(output, dict) or set(output) != {"description", "groups"}:
        raise ValueError("Expected description and groups.")
    _summary(output["description"])
    groups = output["groups"]
    if not isinstance(groups, list) or not task["min_groups"] <= len(groups) <= task["max_groups"]:
        raise ValueError(f"Expected {task['min_groups']}..{task['max_groups']} subgroups.")
    ids = []
    slugs = set()
    for group in groups:
        if not isinstance(group, dict) or set(group) != {"title", "description", "theme_ids"}:
            raise ValueError("Expected title, description and theme_ids.")
        slug = theme_slug(_title(group["title"]))
        if slug in slugs:
            raise ValueError("Duplicate subgroup title.")
        slugs.add(slug)
        _summary(group["description"])
        members = group["theme_ids"]
        if (not isinstance(members, list) or not all(isinstance(i, str) for i in members)
                or not task["min_themes"] <= len(members) <= task["max_themes"]):
            raise ValueError(f"Subgroup must contain {task['min_themes']}..{task['max_themes']} theme IDs.")
        ids.extend(members)
    if task["min_groups"]:
        _partition(ids, [t["id"] for t in task["themes"]], "Subgroup")
    return output


def validate_descriptions(output, task):
    if not isinstance(output, dict) or set(output) != {"descriptions"} or not isinstance(output["descriptions"], list):
        raise ValueError("Expected descriptions array.")
    ids = []
    for row in output["descriptions"]:
        if not isinstance(row, dict) or set(row) != {"id", "description"} or not isinstance(row["id"], str):
            raise ValueError("Expected ID and description.")
        ids.append(row["id"])
        _summary(row["description"])
    _partition(ids, [row["id"] for row in task["items"]], "Description")
    return output


def validate_tree(output, task):
    """Validate an explicit bounded forest over immutable input node IDs."""
    if not isinstance(output, dict) or set(output) != {"roots", "groups"}:
        raise ValueError("Expected roots and groups.")
    roots, groups = output["roots"], output["groups"]
    leaves = {n["id"] for n in task["nodes"]}
    if (not isinstance(roots, list) or not 1 <= len(roots) <= task["max_roots"]
            or not all(isinstance(i, str) for i in roots)):
        raise ValueError(f"Expected 1..{task['max_roots']} semantic roots.")
    if not isinstance(groups, list) or not 1 <= len(groups) < len(leaves):
        raise ValueError("Invalid number of semantic parents.")
    by_id = {}
    for group in groups:
        if not isinstance(group, dict) or set(group) != {"id", "title", "description", "children"}:
            raise ValueError("Expected parent ID, title, description and children.")
        ident = group["id"]
        if not isinstance(ident, str) or not re.fullmatch(r"g[1-9][0-9]{0,2}", ident) or ident in by_id:
            raise ValueError("Parent IDs must be unique g1, g2, ...")
        _title(group["title"])
        _summary(group["description"])
        children = group["children"]
        if (not isinstance(children, list) or not 2 <= len(children) <= task["max_children"]
                or not all(isinstance(i, str) for i in children)):
            raise ValueError(f"Parents must contain 2..{task['max_children']} child IDs.")
        by_id[ident] = group
    if any(ident not in by_id for ident in roots):
        raise ValueError("Roots must reference semantic parents, not ungrouped input nodes.")
    seen = set()
    seen_leaves = []
    def visit(ident, depth):
        if ident in seen:
            raise ValueError(f"Repeated or cyclic tree node: {ident}")
        seen.add(ident)
        if ident in leaves:
            seen_leaves.append(ident)
            return
        if ident not in by_id:
            raise ValueError(f"Unknown tree node: {ident}")
        if depth > task["max_depth"]:
            raise ValueError("Semantic tree exceeds depth limit.")
        for child in by_id[ident]["children"]:
            visit(child, depth + 1)
    for root in roots:
        visit(root, 1)
    _partition(seen_leaves, leaves, "Tree")
    if set(by_id) - seen:
        raise ValueError("Tree contains unreachable semantic parents.")
    return output


def _read(workspace, state, folder, task, validator):
    path = safe_path(workspace, f"{state}/{folder}/{task['key']}.json")
    return validator(json.loads(path.read_text(encoding="utf-8")), task)


def _node(title, description, *, theme_ids=None, children=None):
    if theme_ids is not None:
        ids = sorted(theme_ids)
        node = {"theme_ids": ids}
    else:
        children = sorted(children, key=lambda n: (n["title"].casefold(), n["id"]))
        ids = [child["id"] for child in children]
        node = {"children": children}
    return {"id": _id(title, ids), "title": title, "description": description, **node}


def refined_nodes(workspace, state, navigation):
    seeds = {seed["id"]: seed for seed in navigation["seeds"]}
    nodes = []
    for task in navigation["refinements"]:
        seed = seeds[task["seed_id"]]
        result = _read(workspace, state, "navigation-refinements", task, validate_refinement)
        children = [_node(g["title"].strip(), g["description"].strip(), theme_ids=g["theme_ids"])
                    for g in result["groups"]]
        if seed.get("virtual"):
            nodes.extend(children)
        elif children:
            nodes.append(_node(seed["title"], result["description"].strip(), children=children))
        else:
            nodes.append(_node(seed["title"], result["description"].strip(), theme_ids=seed["theme_ids"]))
    return sorted(nodes, key=lambda n: (n["title"].casefold(), n["id"]))


def _theme_ids(node):
    if "theme_ids" in node:
        return node["theme_ids"]
    return [ident for child in node["children"] for ident in _theme_ids(child)]


def _node_rows(nodes, themes):
    return [{"id": node["id"], "title": node["title"], "description": node["description"],
             "theme_count": len(_theme_ids(node)),
             "examples": [themes[key]["title"][:100] for key in sorted(_theme_ids(node))[:TREE_EXAMPLES]]}
            for node in nodes]


def _batches(rows, maximum):
    """Prefer shared subject terms to arbitrary page-number buckets."""
    rows = {r["id"]: r for r in rows}
    features = {ident: set(re.findall(r"[^\W_]+", (
        row["title"] + " " + row["description"] + " " + " ".join(row["examples"])
    ).casefold())) - {"the", "and", "for", "with", "of", "to", "in", "a", "an"}
                for ident, row in rows.items()}
    remaining = set(rows)
    for size in balanced_sizes(len(rows), maximum):
        vocabulary = set()
        batch = []
        for _ in range(size):
            ident = min(remaining, key=lambda i: (-len(vocabulary & features[i]), i))
            remaining.remove(ident)
            vocabulary.update(features[ident])
            batch.append(rows[ident])
        yield sorted(batch, key=lambda r: r["id"])


def prepare_trees(nodes, themes):
    if len(nodes) <= BRANCH_MAX:
        return {"schema": VERSION, "tasks": []}
    tasks = []
    for batch in _batches(_node_rows(nodes, themes), TREE_BATCH):
        tasks.append(_task("tree", {
            "nodes": batch, "max_roots": min(8, max(2, (len(batch)+5)//6)),
            "max_children": BRANCH_MAX, "max_depth": TREE_DEPTH,
        }))
    return {"schema": VERSION, "tasks": tasks}


def read_trees(workspace, state, folder, nodes, tasks):
    if not tasks["tasks"]:
        return nodes
    leaves = {n["id"]: n for n in nodes}
    roots = []
    for task in tasks["tasks"]:
        result = _read(workspace, state, folder, task, validate_tree)
        by_id = {g["id"]: g for g in result["groups"]}
        def resolve(ident):
            if ident in leaves:
                return leaves[ident]
            group = by_id[ident]
            return _node(group["title"].strip(), group["description"].strip(),
                         children=[resolve(child) for child in group["children"]])
        roots.extend(resolve(ident) for ident in result["roots"])
    return sorted(roots, key=lambda n: (n["title"].casefold(), n["id"]))


def coverage(titles):
    titles = list(dict.fromkeys(titles))
    if not titles:
        return "No subject areas are present."
    selected = titles[:5]
    text = "Covers " + "; ".join(selected)
    if len(titles) > len(selected):
        text += "; and related subject areas"
    return text[:340].rstrip(" ;") + "."


def _overflow(nodes, themes):
    # Only needed for exceptionally large corpora after two bounded LLM passes.
    # Preserve a real tree even here; never paginate the theme folder overview.
    while len(nodes) > BRANCH_MAX:
        lookup = {n["id"]: n for n in nodes}
        reduced = []
        for batch in _batches(_node_rows(nodes, themes), BRANCH_MAX):
            children = [lookup[row["id"]] for row in batch]
            if len(children) == 1:
                reduced.extend(children)
            else:
                titles = [child["title"] for child in children]
                reduced.append(_node(titles[0][:72] + " and related areas",
                                     coverage(titles), children=children))
        nodes = reduced
    return nodes


def read_navigation(workspace, state, inventory, groups, plan, parents, top):
    expected = prepare_navigation(inventory, groups)
    if plan != expected:
        raise ValueError("Navigation tasks differ from certified themes.")
    themes = collect_themes(inventory)
    nodes = refined_nodes(workspace, state, expected)
    expected_parents = prepare_trees(nodes, themes)
    if parents != expected_parents:
        raise ValueError("Parent tree tasks differ from verified refinements.")
    nodes = read_trees(workspace, state, "navigation-parents", nodes, expected_parents)
    expected_top = prepare_trees(nodes, themes)
    if top != expected_top:
        raise ValueError("Root tree tasks differ from verified parent trees.")
    nodes = read_trees(workspace, state, "navigation-roots", nodes, expected_top)
    nodes = _overflow(nodes, themes)
    descriptions = dict(expected["direct"])
    for task in expected["descriptions"]:
        result = _read(workspace, state, "navigation-descriptions", task, validate_descriptions)
        descriptions.update({r["id"]: r["description"].strip() for r in result["descriptions"]})
    return {"nodes": nodes, "descriptions": descriptions}


def _compact_component(slug, identity, limit, allocated):
    """Keep short names; otherwise use a readable stem and stable hash.

    All inputs are canonical ASCII slugs. Uniqueness is scoped to siblings,
    with deterministic collision handling independent of model output order.
    """
    if len(slug) <= limit and slug not in allocated:
        allocated.add(slug)
        return slug
    for attempt in range(1024):
        digest = _hash(["theme-path", identity, attempt])
        if limit > 9:
            prefix = re.sub(r"-+", "-", slug)[:limit - 9].rstrip("-")
            candidate = prefix + "-" + digest[:8] if prefix else digest[:limit]
        else:
            candidate = digest[:limit]
        # Hash-only names could theoretically equal a Windows reserved device
        # stem at very small limits. Only use portable, canonical components.
        if theme_slug(candidate) != candidate:
            candidate = digest[:limit]
        if candidate not in allocated and theme_slug(candidate) == candidate:
            allocated.add(candidate)
            return candidate
    raise ValueError("Unable to allocate a unique compact theme path component.")


def _navigation_depth(nodes):
    stack = [(node, 1) for node in nodes]
    seen = set()
    depth = 0
    while stack:
        node, level = stack.pop()
        if node["id"] in seen:
            raise ValueError("Repeated navigation node.")
        seen.add(node["id"])
        depth = max(depth, level)
        stack.extend((child, level + 1) for child in node.get("children", []))
    return depth


def _theme_files(ids, folder):
    allocated = set()
    return {key: f"{folder}/{_compact_component(key, key, MAX_THEME_STEM, allocated)}.md"
            for key in sorted(ids)}


def navigation_layout(themes, navigation):
    """Resolve paths in Python; validate coverage and every semantic folder."""
    nodes = navigation["nodes"]
    if not nodes:
        if len(themes) > LEAF_MAX:
            raise ValueError("Large inventory needs a semantic navigation tree.")
        return _theme_files(themes, "themes"), []
    if len(nodes) > BRANCH_MAX:
        raise ValueError("Too many root branches.")
    # Allocate a budget across the deepest complete path, rather than only
    # limiting each folder in isolation. Keep tree depth and full display
    # labels unchanged, including on Windows workspaces without long paths.
    depth = _navigation_depth(nodes)
    folder_limit = min(MAX_FOLDER_COMPONENT,
                       (MAX_THEME_RELATIVE_PATH - len("themes") - THEME_TAIL_BUDGET) // depth - 1)
    if folder_limit < 6:
        raise ValueError("Theme tree is too deep for the portable relative path budget.")
    paths = {}
    folders = []
    seen_nodes = set()
    def descend(children, parent):
        allocated = set()
        for node in sorted(children, key=lambda n: (n["title"].casefold(), n["id"])):
            if node["id"] in seen_nodes:
                raise ValueError("Repeated navigation node.")
            seen_nodes.add(node["id"])
            slug = _compact_component(theme_slug(node["title"]), node["id"],
                                      folder_limit, allocated)
            path = parent + "/" + slug
            folder = {"path": path, "parent": parent, "title": node["title"],
                      "description": node["description"], "theme_ids": []}
            folders.append(folder)
            if "theme_ids" in node:
                ids = node["theme_ids"]
                if not LEAF_MIN <= len(ids) <= LEAF_MAX:
                    raise ValueError("Leaf folder size outside 5..24 themes.")
                folder["theme_ids"] = ids
                if len(set(ids)) != len(ids) or any(key not in themes or key in paths for key in ids):
                    raise ValueError("Unknown or duplicate theme in navigation.")
                paths.update(_theme_files(ids, path))
            else:
                if not 2 <= len(node["children"]) <= BRANCH_MAX:
                    raise ValueError("Parent folder size outside 2..12 branches.")
                descend(node["children"], path)
    descend(nodes, "themes")
    if set(paths) != set(themes):
        raise ValueError("Navigation tree does not cover every theme exactly once.")
    if any(len(path) > MAX_THEME_RELATIVE_PATH for path in paths.values()):
        raise ValueError("Generated theme path exceeds portable relative path budget.")
    return paths, folders


def main():
    from phase_b_contract import checked_b
    mode = sys.argv[1]
    inputs = json.load(sys.stdin)["inputs"]
    workspace = Path.cwd()
    state = "okf-v4/state-c"
    _, catalog, _ = checked_b(workspace, root="okf-v4/phase-b", stage="B")
    inventory = catalog["concepts"]
    groups = read_hierarchy(workspace, inventory, inputs["theme_tasks"], state)
    plan = prepare_navigation(inventory, groups)
    if mode == "prepare":
        result = plan
    else:
        if inputs["navigation"] != plan:
            raise ValueError("Navigation tasks differ from certified themes.")
        themes = collect_themes(inventory)
        nodes = refined_nodes(workspace, state, plan)
        parents = prepare_trees(nodes, themes)
        if mode == "parents":
            result = parents
        elif mode == "roots":
            if inputs["parents"] != parents:
                raise ValueError("Parent tree tasks differ from verified refinements.")
            nodes = read_trees(workspace, state, "navigation-parents", nodes, parents)
            result = prepare_trees(nodes, themes)
        else:
            raise ValueError("Unknown navigation mode.")
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
