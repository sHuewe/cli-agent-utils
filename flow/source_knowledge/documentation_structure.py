"""Publication-only, bounded chapter planning for human documentation.

Section tasks and review keys belong to the existing plan. This module only
orders reviewed sections and adds audience-specific navigation and abstracts.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import re

import pipeline as p

REVISION = "source.docs-outline.v1"
BATCH = 24
MAX_TOPICS = 16
MIN_TOPICS = 3

CATEGORY_TITLES = {
    "architecture": "Architecture",
    "behavior": "Capabilities and behavior",
    "interface": "Interfaces and integration",
    "configuration": "Configuration",
    "data": "Data and information model",
    "workflow": "Workflows and processes",
    "security": "Security",
    "operations": "Operations and deployment",
    "constraint": "Constraints and limitations",
}


def _text(value, lo, hi, field):
    value = p.bounded(value, lo, hi, field)
    if re.search(r"[\r\n\x00<>]|\]\s*\(|\x60{3}|^\s*[-#]", value):
        raise ValueError(f"{field} must be plain single-line text.")
    return value


def _partition(ids, expected, label):
    if any(not isinstance(i, str) for i in ids):
        raise ValueError(f"{label} IDs must be strings.")
    counts = Counter(ids)
    missing = sorted(set(expected) - counts.keys())
    unknown = sorted(counts.keys() - set(expected))
    duplicates = sorted(k for k, n in counts.items() if n > 1)
    if missing or unknown or duplicates:
        raise ValueError(f"{label} partition mismatch: missing={missing[:10]}, unknown={unknown[:10]}, duplicate={duplicates[:10]}")


def _batches(rows):
    # Deterministic local grouping based on existing related-topic edges and
    # lexical overlap. The model decides actual ordered chapters within each
    # bounded batch; there is no unbounded global prompt.
    lookup = {row["id"]: row for row in rows}
    remaining = set(lookup)
    features = {i: set(re.findall(r"[^\W_]+", row["title"].casefold()))
                for i, row in lookup.items()}
    count = (len(rows) + BATCH - 1) // BATCH
    size, extra = divmod(len(rows), count)
    for n in range(count):
        batch, words, related = [], set(), set()
        for _ in range(size + (n < extra)):
            ident = min(remaining, key=lambda i: (
                -(4 * (i in related) + len(words & features[i])),
                p.normalized(lookup[i]["title"]), i))
            remaining.remove(ident)
            row = lookup[ident]
            batch.append(row)
            words.update(features[ident])
            related.update(row["related"])
        yield batch


def _row(topic, items):
    ids = topic["item_ids"]
    # Deterministic bounded evidence samples, not all section bodies.
    sampled = [items[i]["statement"][:240] for i in ids[:2]]
    return {"id": topic["id"], "title": topic["title"],
            "related": topic["related"], "examples": sampled}


def _task(workspace, kind, metadata, payload):
    version = p.digest({
        "revision": REVISION,
        "prompt": p.digest(p.prompt_contract_bytes(p.ROOT / f"prompts/{kind}.md")),
        "schema": p.digest(p.prompt_contract_bytes(p.ROOT / f"schemas/{kind}.json")),
    })
    ident = p.key(kind, [metadata, payload, version])
    return {"key": ident, **metadata,
            "payload": p.artifact(workspace, "docs-structure", ident, payload)}


def prepare(workspace, knowledge, topics, planned):
    items = {i["id"]: i for i in knowledge["items"]}
    expected = {task["topic"] for task in planned["tasks"]}
    groups = defaultdict(list)
    for topic in sorted(topics["topics"], key=p.topic_order):
        if topic["id"] in expected:
            groups[topic["view"], topic["category"]].append(_row(topic, items))
    _partition([r["id"] for rows in groups.values() for r in rows], expected, "Outline")
    chapters = []
    overview = []
    views = []
    for view in p.VIEW_TITLES:
        for category in p.VIEW_CATEGORIES[view]:
            rows = groups[view, category]
            if not rows:
                continue
            if view not in views:
                views.append(view)
            # Sample different positions to include broad project information.
            positions = sorted({0, len(rows)//2, len(rows)-1})
            overview.append({"view": view, "category": category,
                             "topics": [{"title": rows[i]["title"],
                                         "evidence": rows[i]["examples"][:1]}
                                        for i in positions]})
            for batch in _batches(rows):
                size = len(batch)
                minimum = (size + MAX_TOPICS - 1) // MAX_TOPICS
                maximum = max(minimum, (size + 7) // 8)
                metadata = {"view": view, "category": category,
                            "topic_ids": [r["id"] for r in batch],
                            "min_groups": minimum, "max_groups": maximum,
                            "min_topics": min(MIN_TOPICS, size), "max_topics": MAX_TOPICS}
                payload = {"language": planned["language"], "category": category,
                           "view": view, "topics": batch}
                chapters.append(_task(workspace, "docs-chapters", metadata, payload))
    abstracts = []
    if views:
        abstracts.append(_task(workspace, "docs-abstract", {"views": views}, {
            "language": planned["language"], "coverage": overview}))
    return {"chapters": chapters, "abstracts": abstracts}


def validate_chapters(output, task):
    if not isinstance(output, dict) or set(output) != {"chapters"} or not isinstance(output["chapters"], list):
        raise ValueError("Expected chapters array.")
    chapters = output["chapters"]
    if not task["min_groups"] <= len(chapters) <= task["max_groups"]:
        raise ValueError(f"Expected {task['min_groups']}..{task['max_groups']} chapters.")
    ids, titles = [], set()
    for chapter in chapters:
        if not isinstance(chapter, dict) or set(chapter) != {"title", "description", "topic_ids"}:
            raise ValueError("Expected title, description and topic_ids.")
        title = p.normalized(_text(chapter["title"], 3, 100, "Chapter title"))
        if title in titles:
            raise ValueError("Duplicate chapter title.")
        titles.add(title)
        _text(chapter["description"], 20, 400, "Chapter description")
        members = chapter["topic_ids"]
        if not isinstance(members, list) or not task["min_topics"] <= len(members) <= task["max_topics"]:
            raise ValueError(f"Chapter must contain {task['min_topics']}..{task['max_topics']} topics.")
        ids.extend(members)
    _partition(ids, task["topic_ids"], "Chapter")
    return output


def validate_abstract(output, task):
    if not isinstance(output, dict) or set(output) != {"project", "views"} or not isinstance(output["views"], list):
        raise ValueError("Expected project and views.")
    _text(output["project"], 40, 1000, "Project abstract")
    ids = []
    for row in output["views"]:
        if not isinstance(row, dict) or set(row) != {"view", "abstract"}:
            raise ValueError("Expected view and abstract.")
        _text(row["abstract"], 40, 1000, "View abstract")
        ids.append(row["view"])
    _partition(ids, task["views"], "Abstract view")
    return output


def read_structure(workspace, knowledge, topics, planned):
    tasks = prepare(workspace, knowledge, topics, planned)
    chapters = defaultdict(list)
    for task in tasks["chapters"]:
        decision = p.load(workspace, f"{p.STATE}/docs/chapters/{task['key']}.json")
        validate_chapters(decision, task)
        chapters[task["view"], task["category"]].extend(decision["chapters"])
    if not tasks["abstracts"]:
        return {"chapters": {}, "project": "", "views": {}}
    task = tasks["abstracts"][0]
    abstract = p.load(workspace, f"{p.STATE}/docs/abstracts/{task['key']}.json")
    validate_abstract(abstract, task)
    return {"chapters": chapters, "project": abstract["project"].strip(),
            "views": {row["view"]: row["abstract"].strip() for row in abstract["views"]}}


def render(sections, structure, links_for):
    """Render two documents, preserving existing section anchors and bodies."""
    documents = defaultdict(list)
    by_topic = defaultdict(list)
    for task, body, refs in sections:
        documents[task["view"]].append(task)
        by_topic[task["topic"]].append((task, body, refs))
    files = {}
    seen = set()
    root = ["# Software documentation", "", "## Project overview", "",
            structure["project"], "", "## Documents", ""]
    for view, title in p.VIEW_TITLES.items():
        if not documents[view]:
            continue
        path = view + "-documentation.md"
        abstract = structure["views"][view]
        root.append(f"- [{title}]({path}) – {abstract}")
        toc = ["# " + title, "", "## Abstract", "", abstract, "", "## Contents", ""]
        body_parts = []
        for category in p.VIEW_CATEGORIES[view]:
            chapters = structure["chapters"].get((view, category), [])
            if not chapters:
                continue
            anchor = p.key("chapter", [view, category])
            name = CATEGORY_TITLES[category]
            toc.append(f"- [{p.label(name)}](#{anchor})")
            body_parts.append(f'<a id="{anchor}"></a>\n## {name}')
            for chapter in chapters:
                nested = len(chapters) > 1
                chapter_title = chapter["title"].strip()
                if nested:
                    subanchor = p.key("subchapter", [view, category, chapter["topic_ids"]])
                    toc.append(f"  - [{p.label(chapter_title)}](#{subanchor})")
                    body_parts.append(f'<a id="{subanchor}"></a>\n### {chapter_title}')
                body_parts.append(chapter["description"].strip())
                for ident in chapter["topic_ids"]:
                    for task, body, refs in by_topic[ident]:
                        if task["view"] != view or task["category"] != category or task["id"] in seen:
                            raise ValueError("Invalid or duplicate section in documentation structure.")
                        seen.add(task["id"])
                        level = 4 if nested else 3
                        for _ in range(level - 2):
                            body = p.demote_headings(body)
                        section = (f'<a id="{task["id"]}"></a>\n'
                                   f'{"#"*level} {task["title"]}\n\n{body}\n\n'
                                   f'{"#"*(level+1)} Source references\n\n{refs}')
                        links = links_for(task)
                        if links:
                            section += f'\n\n{"#"*(level+1)} Related sections\n\n' + "\n".join(links)
                        body_parts.append(section)
        files[path] = ("\n".join(toc) + "\n\n" + "\n\n".join(body_parts) + "\n").encode("utf-8")
    if seen != {task["id"] for task, _, _ in sections}:
        raise ValueError("Documentation outline does not cover every reviewed section.")
    if files:
        files["index.md"] = ("\n".join(root) + "\n").encode("utf-8")
    return files
