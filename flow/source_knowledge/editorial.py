"""Question-driven publication; all model outputs are bounded and checkpointed."""
from __future__ import annotations

import argparse
from collections import defaultdict
import fnmatch
import json
from pathlib import Path
import re
import stat
import sys

import pipeline as p
import global_outline as go

BASE = "source-knowledge/state/editorial"
LEVELS = ("essential", "supporting", "reference", "redundant", "irrelevant")
STATUSES = ("answered", "partial", "missing_evidence")
VIEWS = ("functional", "technical")
DEFAULTS = {"detail_level": "medium", "max_facts": 48, "selection_batch_size": 12,
            "gap_chunks": 8, "documentation_spec": {}, "articles": []}
STAGES = ("design", "select", "gap", "gap-review", "write", "review")


def string(value, maximum=300):
    value = p.bounded(value, 1, maximum, "editorial text")
    if "\n" in value or "\r" in value or "\x00" in value:
        raise ValueError("Expected single-line editorial text.")
    return value


def questions(value):
    if not isinstance(value, list) or len(value) > 24:
        raise ValueError("Expected at most 24 questions.")
    result = [string(x, 400) for x in value]
    if len(set(map(p.normalized, result))) != len(result):
        raise ValueError("Duplicate questions.")
    return result


def chapter_spec(value):
    if not isinstance(value, dict) or set(value) - {"title", "goal", "questions"}:
        raise ValueError("Invalid chapter specification.")
    return {"title": string(value.get("title"), 100),
            "goal": string(value.get("goal", value.get("title")), 400),
            "questions": questions(value.get("questions", []))}


def configuration(raw):
    if not isinstance(raw, dict) or set(raw) - (DEFAULTS.keys() | go.DEFAULTS.keys()):
        raise ValueError("Unknown editorial flow input.")
    cfg = {**DEFAULTS, **raw}
    if cfg["detail_level"] not in ("short", "medium", "full"):
        raise ValueError("detail_level must be short, medium or full.")
    for name, lo, hi in (("max_facts", 1, 96), ("selection_batch_size", 1, 24),
                         ("gap_chunks", 0, 24)):
        if type(cfg[name]) is not int or not lo <= cfg[name] <= hi:
            raise ValueError(f"{name} must be {lo}..{hi}.")
    spec = cfg["documentation_spec"]
    if not isinstance(spec, dict) or set(spec) - {"audience", "allow_additional_chapters", *VIEWS}:
        raise ValueError("Invalid documentation_spec.")
    allow = spec.get("allow_additional_chapters", True)
    if type(allow) is not bool:
        raise ValueError("allow_additional_chapters must be boolean.")
    clean = {"audience": string(spec.get("audience", "Software users and developers")),
             "allow_additional_chapters": allow}
    for view in VIEWS:
        part = spec.get(view, {})
        if not isinstance(part, dict) or set(part) - {"chapters", "questions"}:
            raise ValueError("Invalid documentation view.")
        rows = part.get("chapters", [])
        if not isinstance(rows, list) or len(rows) > 16:
            raise ValueError("Expected at most 16 chapters.")
        rows = [chapter_spec(x) for x in rows]
        if len({p.normalized(x["title"]) for x in rows}) != len(rows):
            raise ValueError("Duplicate specified chapter titles.")
        qs = questions(part.get("questions", []))
        all_q = [*qs, *(q for row in rows for q in row["questions"])]
        if len(set(map(p.normalized, all_q))) != len(all_q):
            raise ValueError("A question must have only one owner per view.")
        clean[view] = {"chapters": rows, "questions": qs}
    cfg["documentation_spec"] = clean
    if not isinstance(cfg["articles"], list) or len(cfg["articles"]) > 32:
        raise ValueError("Expected at most 32 articles.")
    articles = []
    for row in cfg["articles"]:
        if not isinstance(row, dict) or set(row) - {"title", "goal", "audience", "questions", "source_paths"}:
            raise ValueError("Invalid article specification.")
        audience = row.get("audience", "user")
        if audience not in ("user", "developer", "both"):
            raise ValueError("Invalid article audience.")
        paths = row.get("source_paths", [])
        if not isinstance(paths, list) or len(paths) > 32:
            raise ValueError("Expected source_paths glob list.")
        paths = [string(x, 250) for x in paths]
        articles.append({"title": string(row.get("title"), 100), "goal": string(row.get("goal"), 400),
                         "audience": audience, "questions": questions(row.get("questions", [])),
                         "source_paths": paths})
    if len({p.normalized(x["title"]) for x in articles}) != len(articles):
        raise ValueError("Duplicate article title.")
    cfg["articles"] = articles
    return cfg


def revision(stage):
    paths = [Path(__file__), p.ROOT / "system/base.md", p.ROOT / "system/editorial.md",
             p.ROOT / f"prompts/editorial-{stage}.md", p.ROOT / f"schemas/editorial-{stage}.json"]
    return p.digest([p.digest(path.read_bytes()) for path in paths])


def task(mode, stage, payload, **meta):
    content = {"mode": mode, "stage": stage, "context": {"payload": payload}, **meta}
    return {**content, "key": p.key(stage, [content, revision(stage)])}


def checkpoint(workspace, mode, stage, row):
    value = p.load(workspace, f"{BASE}/{mode}/{stage}/{row['key']}.json")
    validate(stage, value, row)
    return value


def exact(rows, expected, message):
    if len(rows) != len(set(rows)) or set(rows) != set(expected):
        raise ValueError(message)


def validate(stage, value, row):
    payload = row["context"]["payload"]
    if not isinstance(value, dict):
        raise ValueError("Expected an object.")
    if stage == "design":
        if set(value) != {"chapters"} or not isinstance(value["chapters"], list) or not 1 <= len(value["chapters"]) <= 16:
            raise ValueError("Invalid chapter design.")
        chapters = [chapter_spec(x) for x in value["chapters"]]
        titles = [x["title"] for x in chapters]
        if len({p.normalized(x) for x in titles}) != len(titles):
            raise ValueError("Duplicate chapter titles.")
        specified = payload["spec"]["chapters"]
        required_titles = [x["title"] for x in specified]
        if [x for x in titles if x in required_titles] != required_titles:
            raise ValueError("Preserve specified chapter titles and their order exactly.")
        if specified and not payload["allow_additional_chapters"] and titles != required_titles:
            raise ValueError("Additional chapters are disabled.")
        actual_questions = [q for x in chapters for q in x["questions"]]
        if len(set(map(p.normalized, actual_questions))) != len(actual_questions):
            raise ValueError("Duplicate questions in chapter design.")
        for spec in specified:
            actual = next(x for x in chapters if x["title"] == spec["title"])
            if actual["goal"] != spec["goal"] or any(q not in actual["questions"] for q in spec["questions"]):
                raise ValueError("Preserve specified chapter goals and questions.")
        if any(q not in actual_questions for q in payload["spec"]["questions"]):
            raise ValueError("A required question was omitted.")
        if any(not x["questions"] for x in chapters):
            raise ValueError("Every chapter needs at least one guiding question.")
    elif stage == "select":
        if set(value) != {"assignments"} or not isinstance(value["assignments"], list):
            raise ValueError("Expected assignments.")
        ids = []
        targets = {x["id"] for x in payload["targets"]}
        for x in value["assignments"]:
            if not isinstance(x, dict) or set(x) != {"item_id", "target_id", "priority"}:
                raise ValueError("Invalid assignment.")
            if x["priority"] not in LEVELS:
                raise ValueError("Unknown priority.")
            if x["priority"] == "irrelevant":
                if x["target_id"] is not None:
                    raise ValueError("Irrelevant facts must not have a target.")
            elif x["target_id"] not in targets:
                raise ValueError("Unknown target ID.")
            ids.append(x["item_id"])
        exact(ids, [x["id"] for x in payload["items"]], "Selection must classify every fact exactly once.")
    elif stage in ("gap", "gap-review"):
        # The same source-range validator as Phase B, including absolute line numbers.
        p.item_rows(value, row["scan"])
    elif stage in ("write", "review"):
        expected = {"body", "summary", "used_item_ids", "coverage"}
        if set(value) != expected:
            raise ValueError("Invalid editorial result fields.")
        body = p.bounded(value["body"], 12, 40000, "editorial body")
        if body.startswith("---") or re.search(r"(?m)^#{1,2}\s", body) or "\x00" in body:
            raise ValueError("No frontmatter or H1/H2 headings in editorial body.")
        if re.search(r"\]\s*\(|<\s*(?:a|img|script|iframe)\b", body, re.I):
            raise ValueError("Publisher owns links and HTML.")
        string(value["summary"], 400)
        ids = value["used_item_ids"]
        allowed = {x["id"] for x in payload["items"]}
        if not isinstance(ids, list) or any(not isinstance(x, str) or x not in allowed for x in ids) or len(set(ids)) != len(ids):
            raise ValueError("Unknown or duplicate used evidence ID.")
        if not set(payload["essential_ids"]) <= set(ids):
            raise ValueError("Essential evidence must be accounted for, including equivalent facts.")
        if not isinstance(value["coverage"], list):
            raise ValueError("Invalid coverage.")
        qids = []
        for x in value["coverage"]:
            if not isinstance(x, dict) or set(x) != {"question_id", "status", "reason", "item_ids"}:
                raise ValueError("Invalid coverage entry.")
            if x["status"] not in STATUSES:
                raise ValueError("Unknown coverage status.")
            string(x["reason"], 400)
            refs = x["item_ids"]
            if not isinstance(refs, list) or any(not isinstance(i, str) or i not in ids for i in refs) or len(set(refs)) != len(refs):
                raise ValueError("Coverage must refer to used facts.")
            if x["status"] == "answered" and not refs:
                raise ValueError("An answered question needs evidence.")
            qids.append(x["question_id"])
        exact(qids, [x["id"] for x in payload["target"]["questions"]], "Coverage must include every question.")
    else:
        raise ValueError("Unknown editorial stage.")
    return value


def batch(rows, size):
    for start in range(0, len(rows), size):
        yield rows[start:start+size]


def outline(workspace, knowledge, topics, cfg):
    old_plan = p.plan(workspace, "docs", knowledge, topics)
    return go.structure(workspace, knowledge, topics, old_plan,
                        settings={k: cfg[k] for k in go.DEFAULTS if k in cfg})


def design_tasks(workspace, knowledge, topics, cfg, language):
    overview = outline(workspace, knowledge, topics, cfg)
    spec = cfg["documentation_spec"]
    result = []
    for view in VIEWS:
        if view not in overview["views"] and not any(spec[view].values()):
            continue
        payload = {"language": language, "view": view, "audience": spec["audience"],
                   "project": overview["project"], "overview": overview["views"].get(view, ""),
                   "suggested_chapters": [{k: c[k] for k in ("title", "description")}
                                          for c in overview["chapters"].get(view, [])],
                   "spec": spec[view], "allow_additional_chapters": spec["allow_additional_chapters"]}
        result.append(task("docs", "design", payload))
    return result


def target(mode, view, row, n):
    ident = p.key("chapter" if mode == "docs" else "article", [view, row["title"]])
    qs = row["questions"] or ([row["goal"]] if mode == "howto" else [])
    return {**row, "id": ident, "view": view, "order": n,
            "questions": [{"id": f"q{i+1}", "text": q} for i, q in enumerate(qs)]}


def targets(workspace, mode, knowledge, topics, cfg, language):
    if mode == "howto":
        if not cfg["articles"]:
            raise ValueError("How-to flow requires at least one article.")
        return [target(mode, "howto", x, n) for n, x in enumerate(cfg["articles"])]
    result = []
    for row in design_tasks(workspace, knowledge, topics, cfg, language):
        for n, chapter in enumerate(checkpoint(workspace, mode, "design", row)["chapters"]):
            result.append(target(mode, row["context"]["payload"]["view"],
                                 {**chapter, "audience": cfg["documentation_spec"]["audience"]}, n))
    return result


def selection_tasks(mode, knowledge, catalog, cfg, language):
    result = []
    groups = [(view, [t for t in catalog if t["view"] == view],
               [i for i in knowledge["items"] if p.audience_view(i["audience"]) == view]) for view in VIEWS]
    if mode == "howto":
        # Both views may contain evidence necessary to execute a task.
        groups = [("howto", [t], knowledge["items"]) for t in catalog]
    for view, candidates, items in groups:
        if not candidates:
            continue
        compact = [{k: t[k] for k in ("id", "title", "goal", "questions", "audience") if k in t} for t in candidates]
        for rows in batch(items, cfg["selection_batch_size"]):
            payload = {"language": language, "view": view, "detail_level": cfg["detail_level"],
                       "targets": compact, "items": [{k: i[k] for k in ("id", "statement", "topic", "category", "audience")} for i in rows]}
            result.append(task(mode, "select", payload))
    return result


def selections(workspace, mode, knowledge, catalog, cfg, language):
    selected = defaultdict(list)
    by_id = {i["id"]: i for i in knowledge["items"]}
    for row in selection_tasks(mode, knowledge, catalog, cfg, language):
        for x in checkpoint(workspace, mode, "select", row)["assignments"]:
            if x["target_id"] is not None:
                selected[x["target_id"]].append((x["priority"], by_id[x["item_id"]]))
    return selected


def choose(rows, cfg):
    # All essential facts are mandatory. Supporting/reference facts may be
    # deliberately omitted, with a transparent audit trail. No arbitrary
    # truncation of essential facts to make an LLM request fit.
    ordered = sorted(rows, key=lambda x: (LEVELS.index(x[0]), x[1]["id"]))
    essential = [i["id"] for level, i in ordered if level == "essential"]
    eligible = {"essential", "supporting"}
    if cfg["detail_level"] == "short":
        eligible = {"essential"}
    elif cfg["detail_level"] == "full":
        eligible.add("reference")
    items, omitted = [], []
    chars = 0
    for priority, item in ordered:
        size = len(item["statement"])
        if priority in eligible and len(items) < cfg["max_facts"] and chars + size <= 22000:
            items.append(item)
            chars += size
        else:
            if priority == "essential":
                raise ValueError("Essential evidence exceeds chapter budget; split the chapter/article or increase max_facts.")
            omitted.append({"item_id": item["id"], "priority": priority,
                            "reason": "detail_or_budget"})
    return items, essential, omitted


def tokens(text):
    return set(re.findall(r"[\w-]{3,}", text.casefold()))


def gap_tasks(workspace, inventory, catalog, selected, cfg, language):
    result = []
    for t in catalog:
        if not cfg["gap_chunks"]:
            continue
        evidence = [e for level, item in selected[t["id"]]
                    if level in ("essential", "supporting") for e in item["evidence"]]
        paths = {e["path"] for e in evidence}
        terms = tokens(" ".join([t["title"], t["goal"], *(q["text"] for q in t["questions"])])) - {
            "the", "and", "how", "what", "with", "for", "from", "this", "that", "which",
            "der", "die", "das", "den", "dem", "des", "ein", "eine", "einer", "und", "oder",
            "wie", "welche", "welcher", "wird", "werden", "kann", "sind", "ist", "mit", "für"}
        ranked = []
        for scan in inventory["tasks"]:
            explicit = any(fnmatch.fnmatchcase(scan["path"], pattern) for pattern in t["source_paths"])
            raw = p.safe(workspace, scan["chunk"]).read_text(encoding="utf-8")
            overlap = sum(e["path"] == scan["path"] and e["start_line"] <= scan["end"] and e["end_line"] >= scan["start"] for e in evidence)
            match = len(terms & tokens(scan["path"] + " " + raw))
            if not explicit and scan["path"] not in paths and match < 2:
                continue
            ranked.append((not explicit, not bool(overlap), -match, -overlap, scan["key"], scan, raw))
        for _, _, _, _, _, scan, raw in sorted(ranked)[:cfg["gap_chunks"]]:
            payload = {"language": language, "target": t, "chunk": raw,
                       "path": scan["path"], "start": scan["start"], "end": scan["end"],
                       "known_facts": [i["statement"] for level, i in selected[t["id"]][:10]
                                       if level in ("essential", "supporting")]}
            result.append(task("howto", "gap", payload, scan=scan, target_id=t["id"]))
    return result


def gap_review_tasks(workspace, inventory, catalog, selected, cfg, language):
    result = []
    for row in gap_tasks(workspace, inventory, catalog, selected, cfg, language):
        proposal = checkpoint(workspace, "howto", "gap", row)
        result.append(task("howto", "gap-review", {**row["context"]["payload"], "proposal": proposal},
                           scan=row["scan"], target_id=row["target_id"]))
    return result


def add_gaps(workspace, inventory, catalog, selected, cfg, language):
    for row in gap_review_tasks(workspace, inventory, catalog, selected, cfg, language):
        result = checkpoint(workspace, "howto", "gap-review", row)
        for item in p.item_rows(result, row["scan"]):
            rows = selected[row["target_id"]]
            # Gap facts are extracted specifically to make the article actionable.
            # Preserve them even at short detail, rather than relegating them to reference details.
            match = next((n for n, (_, i) in enumerate(rows) if i["id"] == item["id"]), None)
            if match is None:
                rows.append(("essential", item))
            else:
                _, prior = rows[match]
                spans = {p.encoded(x): x for x in prior["evidence"] + item["evidence"]}
                rows[match] = ("essential", {**prior, "evidence": [spans[k] for k in sorted(spans)]})


def write_tasks(workspace, mode, inventory, knowledge, topics, catalog, cfg, language):
    chosen = selections(workspace, mode, knowledge, catalog, cfg, language)
    if mode == "howto":
        add_gaps(workspace, inventory, catalog, chosen, cfg, language)
    overview = outline(workspace, knowledge, topics, cfg) if mode == "docs" else {"project": "", "views": {}}
    result = []
    for t in catalog:
        items, essential, omitted = choose(chosen[t["id"]], cfg)
        neighbors = [{"title": x["title"], "goal": x["goal"]} for x in catalog
                     if mode == "docs" and x["view"] == t["view"] and x["id"] != t["id"]]
        payload = {"language": language, "mode": mode, "target": t, "detail_level": cfg["detail_level"],
                   "project": overview["project"], "overview": overview["views"].get(t["view"], ""),
                   "neighbors": neighbors, "items": items, "essential_ids": essential}
        result.append(task(mode, "write", payload, omitted=omitted))
    return result


def review_tasks(workspace, mode, writes):
    drafts = [(row, checkpoint(workspace, mode, "write", row)) for row in writes]
    result = []
    for row, draft in drafts:
        payload = row["context"]["payload"]
        t = payload["target"]
        neighbors = [{"title": other["context"]["payload"]["target"]["title"], "summary": value["summary"]}
                     for other, value in drafts if mode == "docs" and other["key"] != row["key"]
                     and other["context"]["payload"]["target"]["view"] == t["view"]]
        result.append(task(mode, "review", {**payload, "draft": draft, "other_drafts": neighbors},
                           omitted=row["omitted"]))
    return result


def publish(workspace, mode, reviews, overview, *, unassigned=None):
    files, report = {}, []
    documents = defaultdict(list)
    for row in reviews:
        result = checkpoint(workspace, mode, "review", row)
        payload = row["context"]["payload"]
        t = payload["target"]
        used = set(result["used_item_ids"])
        refs = p.source_refs([i for i in payload["items"] if i["id"] in used])
        text = result["body"] + ("\n\n### Source references\n\n" + refs if refs else "")
        if mode == "howto":
            path = p.slug(t["title"]) + "-" + t["id"][-12:] + ".md"
            files[path] = ("# " + t["title"] + "\n\n" + text + "\n").encode("utf-8")
            documents["howto"].append((t, path))
        else:
            documents[t["view"]].append((t, text))
        report.append({"title": t["title"], "id": t["id"], "view": t["view"],
                       "questions": [{"question": q["text"], **next(x for x in result["coverage"] if x["question_id"] == q["id"])}
                                     for q in t["questions"]],
                       "used_item_ids": result["used_item_ids"], "omitted": row["omitted"],
                       "unused_selected_ids": sorted({i["id"] for i in payload["items"]} - used)})
    index = ["# Software documentation" if mode == "docs" else "# How-to guides", ""]
    if mode == "docs":
        index.extend([overview["project"], ""])
        for view, parts in documents.items():
            path = view + "-documentation.md"
            title = p.VIEW_TITLES[view]
            index.extend([f"## [{title}]({path})", ""])
            toc, body = [], []
            for t, text in parts:
                link = f"[{p.label(t['title'])}](#{t['id']})"
                toc.append("- " + link)
                index.append(f"- [{p.label(t['title'])}]({path}#{t['id']})")
                body.append(f'<a id="{t["id"]}"></a>\n## {t["title"]}\n\n{text}')
            index.append("")
            files[path] = ("\n\n".join(["# " + title, overview["project"], overview["views"].get(view, ""),
                                         "## Contents\n\n" + "\n".join(toc), *body]) + "\n").encode("utf-8")
    else:
        index.extend(f"- [{p.label(t['title'])}]({path})" for t, path in documents["howto"])
    index.extend(["", "[Coverage report](coverage.json)", ""])
    files["index.md"] = "\n".join(index).encode("utf-8")
    files["coverage.json"] = p.encoded({"schema": "source.editorial.coverage.v1", "sections": report,
                                          "unassigned": unassigned or []})
    manifest = {"schema": "source.publication.v1", "mode": mode,
                "plan": p.digest(reviews), "files": {name: p.digest(raw) for name, raw in files.items()}}
    files["manifest.json"] = p.encoded(manifest)
    target_dir = f"source-knowledge/{mode}"
    dest = p.safe(workspace, target_dir, missing=True)
    if dest.exists():
        old = p.load(workspace, target_dir + "/manifest.json")
        if old.get("schema") != manifest["schema"] or old.get("mode") != mode:
            raise ValueError("Unmanaged publication directory.")
        observed = set()
        for path in dest.rglob("*"):
            st = path.lstat()
            if p.unsafe(st):
                raise ValueError("Unsafe existing output path.")
            if stat.S_ISREG(st.st_mode):
                observed.add(path.relative_to(dest).as_posix())
            elif not stat.S_ISDIR(st.st_mode):
                raise ValueError("Nonregular output entry.")
        if observed != set(old["files"]) | {"manifest.json"} or any(
                p.digest(p.safe(workspace, target_dir + "/" + name).read_bytes()) != sha
                for name, sha in old["files"].items()):
            raise ValueError("Existing generated output was manually changed; preserve it before regeneration.")
        if old == manifest:
            return {"status": "unchanged", "root": target_dir, "files": len(files)-1}
    p.snapshot(workspace, target_dir, files, "manifest.json", protected_inputs=(p.STATE, "flow/source_knowledge"))
    return {"status": "ok", "root": target_dir, "files": len(files)-1}


def run(workspace, mode, action, raw):
    cfg = configuration(raw)
    inventory, knowledge, topics = p.checked_registry(workspace)
    language = inventory["config"]["language"]
    if action == "design":
        return {"tasks": design_tasks(workspace, knowledge, topics, cfg, language)}
    catalog = targets(workspace, mode, knowledge, topics, cfg, language)
    if action == "select":
        return {"tasks": selection_tasks(mode, knowledge, catalog, cfg, language)}
    if action in ("gap", "gap-review"):
        chosen = selections(workspace, mode, knowledge, catalog, cfg, language)
        helper = gap_tasks if action == "gap" else gap_review_tasks
        return {"tasks": helper(workspace, inventory, catalog, chosen, cfg, language)}
    writes = write_tasks(workspace, mode, inventory, knowledge, topics, catalog, cfg, language)
    if action == "write":
        return {"tasks": writes}
    reviews = review_tasks(workspace, mode, writes)
    if action == "review":
        return {"tasks": reviews}
    if action == "publish":
        overview = outline(workspace, knowledge, topics, cfg) if mode == "docs" else {}
        unassigned = []
        for row in selection_tasks(mode, knowledge, catalog, cfg, language):
            payload = row["context"]["payload"]
            for x in checkpoint(workspace, mode, "select", row)["assignments"]:
                if x["target_id"] is None:
                    unassigned.append({"item_id": x["item_id"], "view": payload["view"],
                                       "candidate_targets": [t["id"] for t in payload["targets"]],
                                       "reason": "irrelevant"})
        return publish(workspace, mode, reviews, overview, unassigned=unassigned)
    raise ValueError("Unknown editorial action.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=(*STAGES, "publish", "validate"))
    parser.add_argument("mode")
    args = parser.parse_args()
    envelope = json.load(sys.stdin)
    if args.action == "validate":
        try:
            validate(args.mode, envelope["output"], envelope["item"])
        except (ValueError, KeyError, TypeError) as exc:
            result = {"valid": False, "error": str(exc)[:4096] or "Invalid proposal."}
        else:
            result = {"valid": True}
    else:
        if args.mode not in ("docs", "howto"):
            parser.error("Expected docs or howto.")
        result = run(Path.cwd().resolve(), args.mode, args.action, envelope.get("flow_input", {}))
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
