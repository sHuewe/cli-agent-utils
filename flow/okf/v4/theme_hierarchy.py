"""Bounded semantic theme grouping for Phase C; never changes Phase B."""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import sys

from migrate_v3 import safe_path, theme_slug

MAX_INDEX_ENTRIES = 80
TARGET_INDEX_ENTRIES = 60
MIN_GROUP_THEMES = 5
MAX_BATCH_THEMES = 160
SCHEMA = "okf.theme-tasks.v1"


def collect_themes(inventory: list[dict]) -> dict[str, dict]:
    """The same canonical normalized tags and memberships as legacy C."""
    themes = {}
    for entry in sorted(inventory, key=lambda x: x["path"]):
        for tag in entry["tags"]:
            key = theme_slug(tag)
            group = themes.setdefault(key, {"title": tag, "members": [], "member_ids": set()})
            if entry["id"] not in group["member_ids"]:
                group["members"].append(entry)
                group["member_ids"].add(entry["id"])
    return themes


def balanced_sizes(total: int, maximum: int) -> list[int]:
    if not total:
        return []
    count = (total + maximum - 1) // maximum
    size, extra = divmod(total, count)
    return [size + (i < extra) for i in range(count)]


def _features(key: str, group: dict) -> set[tuple[str, str]]:
    # Co-occurrence in real concepts is stronger than shared words.
    # No external embedding model or new dependency is required.
    features = {("concept", ident) for ident in group["member_ids"]}
    features.update(("word", word) for word in re.findall(r"[^\W_]+", group["title"].casefold())
                    if len(word) >= 3)
    return features


def prepare_from_inventory(inventory: list[dict]) -> dict:
    themes = collect_themes(inventory)
    result = {"schema": SCHEMA, "theme_count": len(themes), "tasks": []}
    if len(themes) <= MAX_INDEX_ENTRIES:
        return result

    # Deterministic, size-balanced batches, grown by shared concept/tag-word
    # affinity. The model performs the actual partition within each batch.
    feature_map = {key: _features(key, group) for key, group in themes.items()}
    inverted = defaultdict(set)
    for key, features in feature_map.items():
        for feature in features:
            inverted[feature].add(key)
    remaining = set(themes)
    for size in balanced_sizes(len(themes), MAX_BATCH_THEMES):
        scores = Counter()
        batch = []
        for _ in range(size):
            key = min(remaining, key=lambda k: (-scores[k], k))
            remaining.remove(key)
            batch.append(key)
            for feature in feature_map[key]:
                weight = 4 if feature[0] == "concept" else 1
                for peer in inverted[feature] & remaining:
                    scores[peer] += weight
        rows = []
        for key in sorted(batch):
            group = themes[key]
            examples = sorted(group["members"], key=lambda x: x["id"])[:2]
            rows.append({"id": key, "title": group["title"],
                         "concept_count": len(group["members"]),
                         "examples": [x["title"][:120] for x in examples]})
        min_groups = (size + MAX_INDEX_ENTRIES - 1) // MAX_INDEX_ENTRIES
        # The number is driven by capacity, not a predefined taxonomy size.
        max_groups = max(min_groups, (size + 49) // 50)
        payload = {"themes": rows, "min_groups": min_groups,
                   "max_groups": max_groups, "min_themes": MIN_GROUP_THEMES,
                   "max_themes": MAX_INDEX_ENTRIES,
                   "target_themes": TARGET_INDEX_ENTRIES,
                   "contract": SCHEMA}
        fingerprint = hashlib.sha256(json.dumps(
            payload, sort_keys=True, ensure_ascii=True, separators=(",", ":")
        ).encode("ascii")).hexdigest()
        result["tasks"].append({"key": "theme-" + fingerprint, **payload})
    return result


def prepare(workspace: Path) -> dict:
    from phase_b_contract import checked_b
    _, catalog, _ = checked_b(workspace, root="okf-v4/phase-b", stage="B")
    return prepare_from_inventory(catalog["concepts"])


def validate_groups(output: object, task: dict) -> list[dict]:
    if not isinstance(output, dict) or set(output) != {"groups"} or not isinstance(output["groups"], list):
        raise ValueError("Expected groups array.")
    groups = output["groups"]
    if not task["min_groups"] <= len(groups) <= task["max_groups"]:
        raise ValueError(f"Expected {task['min_groups']}..{task['max_groups']} groups for this batch.")
    expected = {theme["id"] for theme in task["themes"]}
    assigned = []
    labels = set()
    for group in groups:
        if not isinstance(group, dict) or set(group) != {"title", "theme_ids"}:
            raise ValueError("Each theme group must contain title and theme_ids.")
        title, ids = group["title"], group["theme_ids"]
        if not isinstance(title, str) or not 3 <= len(title.strip()) <= 100:
            raise ValueError("Expected a meaningful English group title (3..100 characters).")
        slug = theme_slug(title.strip())
        if slug in labels:
            raise ValueError(f"Duplicate group title: {title!r}.")
        labels.add(slug)
        if not isinstance(ids, list) or any(not isinstance(i, str) for i in ids):
            raise ValueError("theme_ids must be an array of string IDs.")
        if not task["min_themes"] <= len(ids) <= task["max_themes"]:
            raise ValueError(f"Group {title!r} must contain {task['min_themes']}..{task['max_themes']} themes, got {len(ids)}.")
        assigned.extend(ids)
    missing = sorted(expected - set(assigned))
    unknown = sorted(set(assigned) - expected)
    repeated = sorted(i for i, count in Counter(assigned).items() if count > 1)
    if missing or unknown or repeated:
        raise ValueError(f"Theme partition mismatch: missing={missing[:20]!r}; unknown={unknown[:20]!r}; duplicate={repeated[:20]!r}.")
    return groups


def read_hierarchy(workspace: Path, inventory: list[dict], tasks: dict | None,
                   state_root: str) -> list[dict]:
    expected = prepare_from_inventory(inventory)
    if tasks is None and not expected["tasks"]:
        return []
    if tasks != expected:
        raise ValueError("Theme grouping tasks differ from the final B inventory.")
    groups = []
    for task in expected["tasks"]:
        path = safe_path(workspace, f"{state_root}/theme-groups/{task['key']}.json")
        output = json.loads(path.read_text(encoding="utf-8"))
        groups.extend(validate_groups(output, task))
    return groups


def layout(themes: dict, groups: list[dict] | None) -> tuple[dict[str, str], list[dict]]:
    """Return exact theme paths and semantic folders, validating global coverage."""
    if len(themes) <= MAX_INDEX_ENTRIES:
        if groups:
            raise ValueError("Small theme inventories must remain flat.")
        return {key: f"themes/{key}.md" for key in themes}, []
    if not groups:
        raise ValueError("Large theme inventory requires classified theme groups.")
    assigned = []
    by_slug = defaultdict(list)
    for group in groups:
        ids = group["theme_ids"]
        title = group["title"].strip()
        if not MIN_GROUP_THEMES <= len(ids) <= MAX_INDEX_ENTRIES:
            raise ValueError("Theme folder size outside allowed bounds.")
        assigned.extend(ids)
        by_slug[theme_slug(title)].append({"title": title, "theme_ids": sorted(ids)})
    if len(assigned) != len(set(assigned)) or set(assigned) != set(themes):
        raise ValueError("Theme hierarchy must cover every theme exactly once.")

    paths = {}
    folders = []
    for slug, parts in sorted(by_slug.items()):
        # Equal labels across batches are combined where capacity permits.
        # Otherwise retain separate, deterministically numbered folders.
        merged = []
        for part in sorted(parts, key=lambda p: (p["title"].casefold(), p["title"], p["theme_ids"])):
            target = next((p for p in merged if len(p["theme_ids"]) + len(part["theme_ids"]) <= MAX_INDEX_ENTRIES), None)
            if target is None:
                merged.append(part.copy())
            else:
                target["theme_ids"] = sorted(target["theme_ids"] + part["theme_ids"])
        for n, part in enumerate(merged, 1):
            # Double hyphen suffix is disjoint from ordinary normalized slugs;
            # use a separate suffix namespace even for reserved tag-- slugs.
            folder = f"themes/{slug}" if len(merged) == 1 else f"themes/{slug}--group-{n:03}"
            label = part["title"] if len(merged) == 1 else f"{part['title']} ({n})"
            folders.append({"path": folder, "title": label, "theme_ids": part["theme_ids"]})
            for ident in part["theme_ids"]:
                paths[ident] = f"{folder}/{ident}.md"
    if len({f["path"].casefold() for f in folders}) != len(folders):
        raise ValueError("Theme folder collision.")
    return paths, folders


if __name__ == "__main__":
    json.load(sys.stdin)
    print(json.dumps(prepare(Path.cwd()), ensure_ascii=True))
