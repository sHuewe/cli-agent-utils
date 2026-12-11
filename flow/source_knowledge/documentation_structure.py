"""Semantic outline planning and publication for human documentation.

The outline is independent of section generation/review keys. Knowledge
categories are hints, not chapter boundaries.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import re

import pipeline as p

REVISION = "source.docs-outline.v2"
BATCH = p.CHAPTER_DEFAULTS["chapter_batch_size"]
MAX_TOPICS = p.CHAPTER_DEFAULTS["chapter_max_topics"]
MIN_TOPICS = p.CHAPTER_DEFAULTS["chapter_min_topics"]
ABSTRACT_BATCH = 6
MAX_SUMMARIES_PER_VIEW = 8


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


def _batches(rows, batch_size=BATCH):
    # Deterministic local grouping based on existing related-topic edges and
    # lexical overlap. The model decides actual ordered chapters within each
    # bounded batch; there is no unbounded global prompt.
    lookup = {row["id"]: row for row in rows}
    remaining = set(lookup)
    features = {i: set(re.findall(r"[^\W_]+", row["title"].casefold()))
                for i, row in lookup.items()}
    count = (len(rows) + batch_size - 1) // batch_size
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


def _row(topic, items, *, samples=2, evidence_chars=240):
    ids = topic["item_ids"]
    # Deterministic bounded evidence samples, not all section bodies.
    sampled = [items[i]["statement"][:evidence_chars] for i in ids[:samples]]
    return {"id": topic["id"], "title": topic["title"],
            "category": topic["category"], "related": topic["related"], "examples": sampled}


def _task(workspace, kind, metadata, payload):
    version = p.digest({
        "revision": REVISION,
        "prompt": p.digest(p.prompt_contract_bytes(p.ROOT / f"prompts/{kind}.md")),
        "schema": p.digest(p.prompt_contract_bytes(p.ROOT / f"schemas/{kind}.json")),
        "system": p.digest(p.prompt_contract_bytes(p.ROOT / "system/structure-docs.md")),
    })
    ident = p.key(kind, [metadata, payload, version])
    return {"key": ident, **metadata,
            "payload": p.artifact(workspace, "docs-structure", ident, payload)}


def prepare(workspace, knowledge, topics, planned, *, chapter_config=None):
    """Prepare bounded semantic chapter tasks across categories, per audience."""
    cfg = p.CHAPTER_DEFAULTS if chapter_config is None else chapter_config
    max_topics = cfg["chapter_max_topics"]
    min_topics = cfg["chapter_min_topics"]
    # The existing response schema allows at most three chapters per call.
    # Further reduce the batch if a smaller per-chapter limit requires it.
    batch_size = min(cfg["chapter_batch_size"], 3 * max_topics)
    items = {i["id"]: i for i in knowledge["items"]}
    expected = {task["topic"] for task in planned["tasks"]}
    groups = defaultdict(list)
    for topic in sorted(topics["topics"], key=p.topic_order):
        if topic["id"] in expected:
            groups[topic["view"]].append(_row(topic, items,
                samples=cfg["chapter_evidence_samples"], evidence_chars=cfg["chapter_evidence_chars"]))
    _partition([r["id"] for rows in groups.values() for r in rows], expected, "Outline")
    chapters = []
    for view in p.VIEW_TITLES:
        rows = groups[view]
        if not rows:
            continue
        for batch in _batches(rows, batch_size):
            size = len(batch)
            minimum = (size + max_topics - 1) // max_topics
            # A small or uneven remainder may require fewer topics per chapter
            # than preferred. Keep the partition feasible without losing topics.
            effective_min = min(min_topics, size // minimum)
            maximum = min(3, size // effective_min, max(minimum, (size + 7) // 8))
            metadata = {"view": view, "topic_ids": [r["id"] for r in batch],
                        "min_groups": minimum, "max_groups": maximum,
                        "min_topics": effective_min, "max_topics": max_topics}
            payload = {"language": planned["language"], "view": view, "topics": batch}
            chapters.append(_task(workspace, "docs-chapters", metadata, payload))
    return {"chapters": chapters}


def read_chapters(workspace, tasks):
    chapters = defaultdict(list)
    for task in tasks["chapters"]:
        decision = p.load(workspace, f"{p.STATE}/docs/chapters/{task['key']}.json")
        validate_chapters(decision, task)
        for chapter in decision["chapters"]:
            ident = p.key("chapter", [task["view"], sorted(chapter["topic_ids"])])
            chapters[task["view"]].append({**chapter, "id": ident})
    return chapters


def prepare_abstract_parts(workspace, knowledge, topics, planned, *, chapter_config=None):
    """Bound each model call to six chapters of one audience."""
    chapters = read_chapters(workspace, prepare(workspace, knowledge, topics, planned, chapter_config=chapter_config))
    items = {i["id"]: i for i in knowledge["items"]}
    rows = {t["id"]: _row(t, items) for t in topics["topics"]}
    tasks = []
    for view in p.VIEW_TITLES:
        group = chapters.get(view, [])
        for offset in range(0, len(group), ABSTRACT_BATCH):
            batch = group[offset:offset+ABSTRACT_BATCH]
            coverage = []
            for chapter in batch:
                members = chapter["topic_ids"]
                # Two short evidence samples from different topic positions.
                positions = sorted({0, len(members)-1})
                coverage.append({
                    "id": chapter["id"], "title": chapter["title"],
                    "description": chapter["description"][:240],
                    "examples": [{"title": rows[members[i]]["title"],
                                  "evidence": rows[members[i]]["examples"][0][:180]}
                                 for i in positions if rows[members[i]]["examples"]],
                })
            metadata = {"view": view, "chapter_ids": [c["id"] for c in batch]}
            tasks.append(_task(workspace, "docs-abstract-part", metadata,
                               {"language": planned["language"], "coverage": coverage}))
    return tasks


def validate_abstract_part(output, task):
    if not isinstance(output, dict) or set(output) != {"summary", "chapters"} or not isinstance(output["chapters"], list):
        raise ValueError("Expected summary and ordered chapters.")
    _text(output["summary"], 40, 400, "Partial abstract")
    ids = []
    for row in output["chapters"]:
        if not isinstance(row, dict) or set(row) != {"id", "stage"}:
            raise ValueError("Expected chapter ID and reading stage.")
        if type(row["stage"]) is not int or not 0 <= row["stage"] <= 4:
            raise ValueError("Reading stage must be an integer from 0 to 4.")
        ids.append(row["id"])
    _partition(ids, task["chapter_ids"], "Chapter order")
    return output


def read_abstract_parts(workspace, knowledge, topics, planned, *, chapter_config=None):
    results = defaultdict(list)
    for task in prepare_abstract_parts(workspace, knowledge, topics, planned, chapter_config=chapter_config):
        result = p.load(workspace, f"{p.STATE}/docs/abstract-parts/{task['key']}.json")
        validate_abstract_part(result, task)
        results[task["view"]].append(result)
    return results


def _sample_summaries(summaries):
    if len(summaries) <= MAX_SUMMARIES_PER_VIEW:
        return summaries
    # Evenly spaced representatives, including first and last. Sampling is
    # for prose only; chapter ordering and publication always use all parts.
    return [summaries[i*(len(summaries)-1)//(MAX_SUMMARIES_PER_VIEW-1)]
            for i in range(MAX_SUMMARIES_PER_VIEW)]


def prepare_abstracts(workspace, knowledge, topics, planned, *, chapter_config=None):
    parts = read_abstract_parts(workspace, knowledge, topics, planned, chapter_config=chapter_config)
    views = [v for v in p.VIEW_TITLES if parts.get(v)]
    if not views:
        return []
    coverage = [{"view": view,
                 "summaries": _sample_summaries([part["summary"] for part in parts[view]])}
                for view in views]
    return [_task(workspace, "docs-abstract", {"views": views},
                  {"language": planned["language"], "coverage": coverage})]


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


def read_structure(workspace, knowledge, topics, planned, *, chapter_config=None):
    chapters = read_chapters(workspace, prepare(workspace, knowledge, topics, planned, chapter_config=chapter_config))
    abstracts = prepare_abstracts(workspace, knowledge, topics, planned, chapter_config=chapter_config)
    if not abstracts:
        return {"chapters": {}, "project": "", "views": {}}
    task = abstracts[0]
    abstract = p.load(workspace, f"{p.STATE}/docs/abstracts/{task['key']}.json")
    validate_abstract(abstract, task)
    parts = read_abstract_parts(workspace, knowledge, topics, planned, chapter_config=chapter_config)
    ordered = {}
    for view, group in chapters.items():
        lookup = {c["id"]: c for c in group}
        rows = [row for part in parts[view] for row in part["chapters"]]
        _partition([row["id"] for row in rows], lookup, "Global chapter order")
        # Stable sort by globally defined reading stages; preserve the
        # model's local order within a stage and deterministic batch order.
        ordered[view] = [lookup[row["id"]] for row in sorted(rows, key=lambda row: row["stage"])]
    return {
        "chapters": ordered,
        "project": abstract["project"].strip(),
        "views": {row["view"]: row["abstract"].strip() for row in abstract["views"]},
    }


def render(sections, structure, links_for):
    """Render a project overview and audience documents with semantic H2 chapters."""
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
        root.append(f"### [{title}]({path})")
        root.extend(["", abstract, ""])
        # Each standalone document starts with the same project introduction,
        # independently of the index and before audience-specific details.
        toc = ["# " + title, "", structure["project"], "",
               "## Overview", "", abstract, "", "## Contents", ""]
        body_parts = []
        for chapter in structure["chapters"][view]:
            anchor = chapter["id"]
            name = chapter["title"].strip()
            description = chapter["description"].strip()
            root.append(f"- [{p.label(name)}]({path}#{anchor})")
            toc.append(f"- [{p.label(name)}](#{anchor}) – {description}")
            body_parts.append(f'<a id="{anchor}"></a>\n## {name}\n\n{description}')
            for ident in chapter["topic_ids"]:
                for task, body, refs in by_topic[ident]:
                    if task["view"] != view or task["id"] in seen:
                        raise ValueError("Invalid or duplicate section in documentation structure.")
                    seen.add(task["id"])
                    body = p.demote_headings(body)
                    section = (f'<a id="{task["id"]}"></a>\n'
                               f'### {task["title"]}\n\n{body}\n\n'
                               f'#### Source references\n\n{refs}')
                    links = links_for(task)
                    if links:
                        section += '\n\n#### Related sections\n\n' + "\n".join(links)
                    body_parts.append(section)
        root.append("")
        files[path] = ("\n".join(toc) + "\n\n" + "\n\n".join(body_parts) + "\n").encode("utf-8")
    if seen != {task["id"] for task, _, _ in sections}:
        raise ValueError("Documentation outline does not cover every reviewed section.")
    if files:
        files["index.md"] = ("\n".join(root) + "\n").encode("utf-8")
    return files
