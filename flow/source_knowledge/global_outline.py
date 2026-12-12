"""Bounded global outline design, independent batched assignment and publication."""
from collections import defaultdict
import tomllib

import pipeline as p
from documentation_structure import _task, _text, _partition, _row, _batches, validate_abstract

CONFIG = "flow/source_knowledge/documentation/config.toml"
DEFAULTS = {"batch_size": 12, "evidence_samples": 1, "evidence_chars": 120,
            "max_chapters": 12}
LIMITS = {"batch_size": 24, "evidence_samples": 2, "evidence_chars": 240,
          "max_chapters": 16}
SUMMARY_BATCH = 24
FAN_IN = 12
REDUCTION_ROUNDS = 2
DESCRIPTION_SAMPLES = 12
KINDS = ("docs-global-summary", "docs-global-reduce-1", "docs-global-reduce-2",
         "docs-global-design", "docs-global-assign", "docs-global-describe",
         "docs-global-abstract")


def config(workspace, settings=None):
    if settings is None:
        # Legacy direct Python callers only. Reusable flows supply settings
        # explicitly via their root/subflow inputs, never a project copy.
        path = p.safe(workspace, CONFIG, missing=True)
        raw = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if set(raw) - {"chapters"} or not isinstance(raw.get("chapters", {}), dict):
            raise ValueError("Expected [chapters] documentation configuration.")
        settings = raw.get("chapters", {})
    if not isinstance(settings, dict) or set(settings) - DEFAULTS.keys():
        raise ValueError("Unknown global chapter configuration field.")
    result = {**DEFAULTS, **settings}
    for key, maximum in LIMITS.items():
        if type(result[key]) is not int or not 1 <= result[key] <= maximum:
            raise ValueError(f"Invalid chapters.{key}: expected integer 1..{maximum}.")
    return result


def _groups(knowledge, topics, planned):
    items = {i["id"]: i for i in knowledge["items"]}
    expected = {task["topic"] for task in planned["tasks"]}
    groups = defaultdict(list)
    for topic in sorted(topics["topics"], key=p.topic_order):
        if topic["id"] in expected:
            groups[topic["view"]].append(topic)
    _partition([t["id"] for rows in groups.values() for t in rows], expected, "Outline")
    return items, groups


def _chunks(rows, size):
    for offset in range(0, len(rows), size):
        yield rows[offset:offset+size]


def _checkpoint(workspace, kind, task):
    value = p.load(workspace, f"{p.STATE}/docs/global/{kind}/{task['key']}.json")
    validate(kind, value, task)
    return value


def _summary_tasks(workspace, knowledge, topics, planned):
    items, groups = _groups(knowledge, topics, planned)
    tasks = []
    for view, group in groups.items():
        rows = [_row(t, items, samples=1, evidence_chars=100) for t in group]
        for batch in _batches(rows, SUMMARY_BATCH):
            compact = [{"title": r["title"][:120], "category": r["category"],
                        "evidence": r["examples"]} for r in batch]
            tasks.append(_task(workspace, "docs-global-summary", {"view": view,
                               "membership": p.digest([r["id"] for r in batch])},
                               {"language": planned["language"], "topics": compact}))
    return tasks


def _summary_level(workspace, knowledge, topics, planned, level):
    if level == 0:
        results = defaultdict(list)
        for task in _summary_tasks(workspace, knowledge, topics, planned):
            results[task["view"]].append(_checkpoint(workspace, "docs-global-summary", task)["summary"])
        return results
    previous = _summary_level(workspace, knowledge, topics, planned, level-1)
    results = defaultdict(list)
    for view, rows in previous.items():
        if len(rows) <= FAN_IN:
            results[view] = rows
            continue
        for task in _reduce_tasks_for_view(workspace, view, rows, planned["language"], level):
            results[view].append(_checkpoint(workspace, f"docs-global-reduce-{level}", task)["summary"])
    return results


def _reduce_tasks_for_view(workspace, view, rows, language, level):
    if len(rows) <= FAN_IN:
        return []
    return [_task(workspace, f"docs-global-reduce-{level}", {"view": view, "batch": n},
                  {"language": language, "summaries": batch})
            for n, batch in enumerate(_chunks(rows, FAN_IN))]


def _design_tasks(workspace, knowledge, topics, planned, cfg):
    summaries = _summary_level(workspace, knowledge, topics, planned, REDUCTION_ROUNDS)
    _, groups = _groups(knowledge, topics, planned)
    tasks = []
    for view, rows in summaries.items():
        if len(rows) > FAN_IN:
            raise ValueError("Global outline exceeds supported reduction capacity.")
        tasks.append(_task(workspace, "docs-global-design",
                           {"view": view, "max_chapters": min(cfg["max_chapters"], len(groups[view]))},
                           {"language": planned["language"], "summaries": rows}))
    return tasks


def _designs(workspace, knowledge, topics, planned, cfg):
    result = {}
    for task in _design_tasks(workspace, knowledge, topics, planned, cfg):
        value = _checkpoint(workspace, "docs-global-design", task)
        result[task["view"]] = [
            {"id": f"c{i+1:02d}", **row} for i, row in enumerate(value["chapters"])]
    return result


def _assignment_tasks(workspace, knowledge, topics, planned, cfg):
    items, groups = _groups(knowledge, topics, planned)
    designs = _designs(workspace, knowledge, topics, planned, cfg)
    tasks = []
    for view, group in groups.items():
        catalog = designs[view]
        for batch in _chunks(group, cfg["batch_size"]):
            rows = [_row(t, items, samples=cfg["evidence_samples"],
                         evidence_chars=cfg["evidence_chars"]) for t in batch]
            # The entire global catalog is available to every assignment batch.
            compact = [{"id": r["id"], "title": r["title"], "category": r["category"],
                        "examples": r["examples"]} for r in rows]
            tasks.append(_task(workspace, "docs-global-assign",
                               {"view": view, "topic_ids": [r["id"] for r in rows],
                                "chapter_ids": [c["id"] for c in catalog]},
                               {"language": planned["language"], "chapters": catalog, "topics": compact}))
    return tasks


def _assigned(workspace, knowledge, topics, planned, cfg):
    designs = _designs(workspace, knowledge, topics, planned, cfg)
    items, groups = _groups(knowledge, topics, planned)
    assignments = defaultdict(dict)
    for task in _assignment_tasks(workspace, knowledge, topics, planned, cfg):
        result = _checkpoint(workspace, "docs-global-assign", task)
        for row in result["assignments"]:
            if row["topic_id"] in assignments[task["view"]]:
                raise ValueError("Duplicate global topic assignment.")
            assignments[task["view"]][row["topic_id"]] = row["chapter_id"]
    result = {}
    for view, group in groups.items():
        _partition(list(assignments[view]), [t["id"] for t in group], "Global assignment")
        by_chapter = defaultdict(list)
        for topic in group:
            by_chapter[assignments[view][topic["id"]]].append(topic)
        result[view] = [(chapter, by_chapter[chapter["id"]]) for chapter in designs[view]
                        if by_chapter[chapter["id"]]]
    return items, result


def _sample(rows, limit):
    if len(rows) <= limit:
        return rows
    return [rows[i*(len(rows)-1)//(limit-1)] for i in range(limit)]


def _description_tasks(workspace, knowledge, topics, planned, cfg):
    items, assigned = _assigned(workspace, knowledge, topics, planned, cfg)
    tasks = []
    for view, group in assigned.items():
        for chapter, topics_in_chapter in group:
            rows = [_row(t, items, samples=1, evidence_chars=120)
                    for t in _sample(topics_in_chapter, DESCRIPTION_SAMPLES)]
            metadata = {"view": view, "chapter_id": chapter["id"],
                        "membership": p.digest([t["id"] for t in topics_in_chapter])}
            payload = {"language": planned["language"], "chapter": chapter,
                       "topic_count": len(topics_in_chapter),
                       "topics": [{"title": r["title"], "examples": r["examples"]} for r in rows]}
            tasks.append(_task(workspace, "docs-global-describe", metadata, payload))
    return tasks


def _chapters(workspace, knowledge, topics, planned, cfg):
    _, assigned = _assigned(workspace, knowledge, topics, planned, cfg)
    descriptions = {}
    for task in _description_tasks(workspace, knowledge, topics, planned, cfg):
        descriptions[task["view"], task["chapter_id"]] = _checkpoint(
            workspace, "docs-global-describe", task)["description"]
    return {view: [{"id": p.key("chapter", [view, p.normalized(chapter["title"])]),
                    "title": chapter["title"],
                    "description": descriptions[view, chapter["id"]],
                    "topic_ids": [t["id"] for t in members]}
                   for chapter, members in group] for view, group in assigned.items()}


def _abstract_tasks(workspace, knowledge, topics, planned, cfg):
    chapters = _chapters(workspace, knowledge, topics, planned, cfg)
    views = [v for v in p.VIEW_TITLES if chapters.get(v)]
    if not views:
        return []
    # Every nonempty chapter contributes a compact description; no IDs.
    coverage = [{"view": v, "summaries": [(c["title"]+": "+c["description"])[:200]
                                           for c in chapters[v]]} for v in views]
    return [_task(workspace, "docs-global-abstract", {"views": views},
                  {"language": planned["language"], "coverage": coverage})]


def tasks(workspace, action, knowledge, topics, planned, *, settings=None):
    cfg = config(workspace, settings)
    args = (workspace, knowledge, topics, planned)
    if action == "docs-global-summary":
        return _summary_tasks(*args)
    if action in ("docs-global-reduce-1", "docs-global-reduce-2"):
        previous = _summary_level(*args, int(action[-1])-1)
        return [task for view, rows in previous.items()
                for task in _reduce_tasks_for_view(workspace, view, rows, planned["language"], int(action[-1]))]
    handlers = {"docs-global-design": _design_tasks, "docs-global-assign": _assignment_tasks,
                "docs-global-describe": _description_tasks, "docs-global-abstract": _abstract_tasks}
    return handlers[action](*args, cfg)


def structure(workspace, knowledge, topics, planned, *, settings=None):
    cfg = config(workspace, settings)
    args = (workspace, knowledge, topics, planned, cfg)
    chapters = _chapters(*args)
    abstract_tasks = _abstract_tasks(*args)
    if not abstract_tasks:
        return {"chapters": {}, "project": "", "views": {}}
    abstract = _checkpoint(workspace, "docs-global-abstract", abstract_tasks[0])
    return {"chapters": chapters, "project": abstract["project"],
            "views": {row["view"]: row["abstract"] for row in abstract["views"]}}


def validate(kind, output, task):
    if kind == "docs-global-abstract":
        return validate_abstract(output, task)
    if not isinstance(output, dict):
        raise ValueError("Expected object.")
    if kind in ("docs-global-summary", "docs-global-reduce-1", "docs-global-reduce-2"):
        if set(output) != {"summary"}:
            raise ValueError("Expected summary.")
        _text(output["summary"], 20, 400, "Summary")
    elif kind == "docs-global-design":
        rows = output.get("chapters")
        if set(output) != {"chapters"} or not isinstance(rows, list) or not 1 <= len(rows) <= task["max_chapters"]:
            raise ValueError("Invalid global chapter count.")
        titles = set()
        for row in rows:
            if not isinstance(row, dict) or set(row) != {"title", "scope"}:
                raise ValueError("Expected chapter title and scope.")
            title = p.normalized(_text(row["title"], 3, 100, "Chapter title"))
            if title in titles:
                raise ValueError("Duplicate chapter title.")
            titles.add(title)
            _text(row["scope"], 20, 160, "Chapter scope")
    elif kind == "docs-global-assign":
        rows = output.get("assignments")
        if set(output) != {"assignments"} or not isinstance(rows, list):
            raise ValueError("Expected assignments.")
        ids = []
        for row in rows:
            if not isinstance(row, dict) or set(row) != {"topic_id", "chapter_id"}:
                raise ValueError("Expected topic_id and chapter_id.")
            if row["chapter_id"] not in task["chapter_ids"]:
                raise ValueError("Unknown chapter ID.")
            ids.append(row["topic_id"])
        _partition(ids, task["topic_ids"], "Topic assignment")
    elif kind == "docs-global-describe":
        if set(output) != {"description"}:
            raise ValueError("Expected description.")
        _text(output["description"], 20, 400, "Chapter description")
    else:
        raise ValueError("Unknown global outline validator.")
    return output
