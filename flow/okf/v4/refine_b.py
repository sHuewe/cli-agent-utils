"""Shared validation and deterministic, coverage-preserving Phase-B refinement.

Only LLM JSON review outputs may request edits. Python creates files,
assigns stable IDs and validates unchanged knowledge-item provenance.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import posixpath
import re
import shutil
import tempfile
import time
from typing import Any

import yaml

from migrate_v3 import safe_path, slugify, theme_slug
from phase_a_contract import checked_phase_a

B_SCHEMA = "okf.phase-b.v1"
B_INVENTORY = "okf.inventory.v1"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def encode(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


# Only retry Windows access/sharing/lock violations. The sum of the
# backoff delays is 30 seconds per filesystem operation; other errors
# (including POSIX permission errors) fail immediately.
_WINDOWS_RETRY_DELAYS = (0.25, 0.5, 1, 2, 4, 4, 4, 4, 4, 4, 2.25)


def _retry_windows_access(operation, *args) -> None:
    for delay in (*_WINDOWS_RETRY_DELAYS, None):
        try:
            operation(*args)
            return
        except OSError as exc:
            if delay is None or getattr(exc, "winerror", None) not in (5, 32, 33):
                raise
            time.sleep(delay)


def _remove_snapshot_tree(path: Path) -> None:
    # A previous rmtree attempt may already have removed part of the tree.
    def remove_remaining() -> None:
        if path.exists():
            shutil.rmtree(path)

    _retry_windows_access(remove_remaining)


def snapshot(
    workspace: Path,
    target_name: str,
    files: dict[str, bytes],
    marker: str,
    *,
    protected_inputs: tuple[str, ...],
) -> None:
    """Atomically publish B output without overlapping any authoritative input.

    The destination must be disjoint from *every* immutable source/state
    directory in either direction. Validate before making any directories or
    staging files, including when the target does not exist yet.
    """
    workspace = workspace.resolve()
    root = safe_path(workspace, target_name + "/.placeholder", must_exist=False).parent
    if not protected_inputs:
        raise ValueError("Snapshot requires explicitly protected input roots.")
    for input_name in protected_inputs:
        protected = safe_path(
            workspace, input_name + "/.placeholder", must_exist=False,
        ).parent
        if (
            root == protected
            or root in protected.parents
            or protected in root.parents
        ):
            raise ValueError(
                f"Phase-B destination overlaps protected input tree: {input_name}"
            )
    if root.exists():
        if root.is_symlink() or not (root / marker).is_file():
            raise ValueError("Refusing to overwrite a different output tree.")
        for item in root.rglob("*"):
            if item.is_symlink() or (hasattr(item, "is_junction") and item.is_junction()):
                raise ValueError("Existing output tree has a symlink/junction.")
    root.parent.mkdir(parents=True, exist_ok=True)
    backup = root.with_name("." + root.name + ".previous")
    if backup.exists() or backup.is_symlink():
        raise ValueError("Previous output backup still exists.")
    staging = Path(tempfile.mkdtemp(prefix=".phase-b-", dir=root.parent))
    try:
        for name, content in files.items():
            if not isinstance(content, bytes):
                raise ValueError("Output content must be bytes.")
            dest = staging.joinpath(*name.split("/"))
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)
        found = {x.relative_to(staging).as_posix() for x in staging.rglob("*") if x.is_file()}
        if found != set(files):
            raise ValueError("Generated tree is incomplete.")
        prior = root.exists()
        if prior:
            _retry_windows_access(os.replace, root, backup)
        try:
            _retry_windows_access(os.replace, staging, root)
        except BaseException as publish_error:
            if prior:
                try:
                    _retry_windows_access(os.replace, backup, root)
                except BaseException as rollback_error:
                    publish_error.add_note(
                        f"Rollback failed; previous snapshot remains at {backup}: "
                        f"{rollback_error!r}"
                    )
            raise
        if prior:
            _remove_snapshot_tree(backup)
    except BaseException as exc:
        # Never replace the original publication/rollback error with a
        # secondary cleanup failure. Leave any unremovable data for inspection.
        try:
            _remove_snapshot_tree(staging)
        except OSError as cleanup_error:
            exc.add_note(f"Staging cleanup failed at {staging}: {cleanup_error!r}")
        raise


def inventory_tasks(catalog: dict, root: str) -> dict:
    items = []
    used = set()
    source_hashes={doc["id"]: doc["sha256"] for doc in catalog["documents"]}
    for c in sorted(catalog["concepts"], key=lambda x: x["path"]):
        if c["document_id"] not in source_hashes:
            raise ValueError("Inventory concept has no source document.")
        # The LLM reviews the whole assignment, not only Markdown.
        # Any change to the source snapshot, content, identity, planned
        # title or complete Knowledge Item payload invalidates checkpoints.
        payload={
            "id":c["id"],"path":c["path"],"title":c["title"],
            "concept_sha256":c["sha256"],
            "source_sha256":source_hashes[c["document_id"]],
            "source_path":c["source_path"],
            "knowledge_item_ids":c["knowledge_item_ids"],
            "knowledge_items":c["knowledge_items"],
        }
        signature=sha(json.dumps(
            payload,sort_keys=True,ensure_ascii=False,separators=(",",":")
        ).encode("utf-8"))[:20]
        key = c["id"].replace(":", "--") + "--" + signature
        if not re.fullmatch(r"[a-z0-9_-]+", key) or key in used:
            raise ValueError("Invalid/duplicate concept inventory checkpoint key.")
        used.add(key)
        items.append({
            "id": c["id"], "key": key, "title": c["title"],
            "path": root + "/" + c["path"],
            "source": root + "/" + c["source_path"],
            "knowledge_item_count": len(c["knowledge_item_ids"]),
            "knowledge_items": c["knowledge_items"],
        })
    return {"schema": "okf.inventory-tasks.v1", "status": "ok",
            "count": len(items), "concepts": items}


def validate_tasks(tasks: Any, catalog: dict, root: str) -> list[dict]:
    expected = inventory_tasks(catalog, root)
    if not isinstance(tasks, dict) or tasks != expected:
        raise ValueError("Inventory tasks do not match the source catalog/content.")
    return expected["concepts"]


def summary(workspace: Path, state: str, item: dict) -> dict:
    value = json.loads(safe_path(
        workspace, f"{state}/summaries/{item['key']}.json"
    ).read_text(encoding="utf-8"))
    return validate_summary(value, item)


def validate_summary(value: object, item: dict) -> dict:
    if not isinstance(value, dict) or value.get("id") != item["id"]:
        raise ValueError(f"Missing or mismatched concept inventory summary: expected id {item['id']!r}.")
    return _semantic(value, item["id"])


def _semantic(value: dict, expected_id: str) -> dict:
    title = value.get("summary")
    tags = value.get("tags")
    if value.get("id", expected_id) != expected_id or not isinstance(title, str) or not 20 <= len(title.strip()) <= 600:
        raise ValueError(f"Invalid LLM summary for {expected_id}")
    if not isinstance(tags, list) or not 1 <= len(tags) <= 5:
        raise ValueError(f"Invalid LLM tags for {expected_id}")
    normalized = set()
    cleaned = []
    for tag in tags:
        if not isinstance(tag, str) or not 2 <= len(tag.strip()) <= 80:
            raise ValueError(f"Invalid LLM tag for {expected_id}")
        name = theme_slug(tag.strip())
        if name not in normalized:
            normalized.add(name)
            cleaned.append(tag.strip())
    return {"summary": title.strip(), "tags": cleaned}


class _UniqueKeySafeLoader(yaml.SafeLoader):
    """Read YAML values faithfully while rejecting duplicate mapping keys."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict:
        if not isinstance(node, yaml.MappingNode):
            raise yaml.constructor.ConstructorError(None, None, "Expected a mapping", node.start_mark)
        result = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str):
                raise ValueError("OKF frontmatter keys must be strings.")
            if key in result:
                raise ValueError(f"Duplicate OKF frontmatter field: {key}")
            result[key] = self.construct_object(value_node, deep=deep)
        return result


def markdown(title: str, body: str) -> bytes:
    if not isinstance(body, str) or not 70 <= len(body.encode("utf-8")) <= 250_000:
        raise ValueError("LLM revision must contain a substantive bounded Markdown document.")
    if not body.startswith("---\n"):
        raise ValueError("Replacement must begin with YAML frontmatter.")
    lines = body.splitlines()
    try:
        closing = lines.index("---", 1)
    except ValueError as exc:
        raise ValueError("Replacement frontmatter requires a closing --- delimiter.") from exc
    if closing < 2 or closing >= len(lines) - 1:
        raise ValueError("Replacement needs frontmatter and substantive body.")
    try:
        # YAML values, rather than their textual spelling, establish the
        # parser-required type. Quotes and comments are therefore supported;
        # null, booleans, numbers, collections and duplicates are rejected.
        metadata = yaml.load("\n".join(lines[1:closing]), Loader=_UniqueKeySafeLoader)
    except yaml.YAMLError as exc:
        raise ValueError("Replacement contains invalid YAML frontmatter.") from exc
    if not isinstance(metadata, dict):
        raise ValueError("Replacement frontmatter must be a YAML mapping.")
    concept_type = metadata.get("type")
    if not isinstance(concept_type, str) or not concept_type.strip():
        raise ValueError("Replacement frontmatter requires a nonempty string type.")
    if metadata.get("title") != title:
        raise ValueError("LLM revision frontmatter title does not match the chosen title.")
    if "/index.md" in body or "\x00" in body:
        raise ValueError("Revised concept contains forbidden navigation/null bytes.")
    return body.encode("utf-8")


def render_replacement(title: str, part: dict) -> bytes:
    """Render JSON fields as YAML; do not parse LLM-generated YAML."""
    concept_type, body = part.get("type"), part.get("body")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Replacement title must be a nonempty string.")
    if not isinstance(concept_type, str) or not concept_type.strip() or len(concept_type) > 180:
        raise ValueError("Replacement type must be a nonempty bounded string.")
    if not isinstance(body, str) or not body.strip() or len(body) > 250_000:
        raise ValueError("Replacement body must be substantive bounded Markdown.")
    if body.lstrip().startswith(("---\n", "---\r\n")):
        raise ValueError("Replacement body must not contain a leading YAML header.")
    # JSON double-quoted strings are valid YAML scalars and avoid ambiguous
    # plain scalars (colons, comments, boolean/date-like titles, etc.).
    header = (
        "type: " + json.dumps(concept_type, ensure_ascii=False) + "\n"
        "title: " + json.dumps(title, ensure_ascii=False) + "\n"
    )
    # Optional legacy metadata is preserved by checkpoint migration.
    extra = part.get("metadata", {})
    if not isinstance(extra, dict) or {"type", "title"} & extra.keys():
        raise ValueError("Replacement metadata cannot override type or title.")
    try:
        normalized = json.loads(json.dumps(extra, ensure_ascii=False, allow_nan=False))
        if normalized != extra:
            raise ValueError("Replacement metadata must be JSON-compatible.")
        if normalized:
            header += yaml.safe_dump(normalized, allow_unicode=True, sort_keys=True,
                                     default_flow_style=False, width=1000000)
    except (TypeError, ValueError, yaml.YAMLError) as exc:
        raise ValueError("Invalid replacement metadata.") from exc
    return markdown(title, "---\n" + header + "---\n" + body)


def quality_parts(review: object, item: dict) -> tuple[str, list]:
    """Validate a task-bound review and prepare its deterministic replacements."""
    if not isinstance(review, dict) or set(review) != {"action", "reason", "parts"}:
        raise ValueError(f"Invalid quality review fields: {item['id']}")
    action, parts = review.get("action"), review.get("parts")
    if action not in ("keep", "rewrite", "split") or not isinstance(parts, list):
        raise ValueError(f"Invalid quality action: {item['id']}")
    reason = review["reason"]
    if not isinstance(reason, str) or not 12 <= len(reason) <= 1200:
        raise ValueError("Invalid quality review reason.")
    if action == "keep":
        if parts:
            raise ValueError("Keep review must not provide replacement parts.")
        return action, []
    if (action == "rewrite" and len(parts) != 1) or (action == "split" and not 2 <= len(parts) <= 8):
        raise ValueError("Rewrite must have one part; split requires 2–8 parts.")
    required = {"title", "type", "body", "knowledge_item_ids", "summary", "tags"}
    covered = []
    for part in parts:
        if not isinstance(part, dict) or not required <= part.keys() or part.keys() - required - {"metadata"}:
            raise ValueError("Invalid quality replacement fields.")
        ids = part["knowledge_item_ids"]
        if not isinstance(ids, list) or not ids or any(not isinstance(i, str) or len(i) < 3 for i in ids):
            raise ValueError("Invalid quality Knowledge Item IDs.")
        covered.extend(ids)
    expected = {ki["id"] for ki in item["knowledge_items"]}
    if len(covered) != len(set(covered)) or set(covered) != expected:
        raise ValueError("Quality review lost or duplicated source Knowledge Items.")
    prepared = []
    for n, part in enumerate(parts):
        title = part["title"]
        if not isinstance(title, str) or not 3 <= len(title) <= 180 or not title.strip():
            raise ValueError("Missing or invalid quality part title.")
        if n == 0 and title != item["title"]:
            raise ValueError("Primary concept must retain its title and descriptive path.")
        if n:
            slugify(title)
        tags = part["tags"]
        if not isinstance(tags, list) or any(not isinstance(t, str) for t in tags) or len(tags) != len(set(tags)):
            raise ValueError("Invalid or duplicate quality tags.")
        prepared.append((part, render_replacement(title, part), _semantic(part, item["id"])))
    return action, prepared


def _unit(original: dict, ident: str, title: str, body: bytes, item_ids: list[str], semantic: dict) -> dict:
    all_items = {x["id"]: x for x in original["knowledge_items"]}
    if not item_ids or any(i not in all_items for i in item_ids) or len(item_ids) != len(set(item_ids)):
        raise ValueError("Revised concept contains missing or duplicate source Knowledge Items.")
    result = dict(original)
    result["id"] = ident
    result["title"] = title
    result["knowledge_item_ids"] = item_ids
    result["knowledge_items"] = [all_items[i] for i in item_ids]
    # Preserve exact source-bound evidence instead of trusting LLM to alter it.
    result["evidence_ranges"] = [
        value for x in result["knowledge_items"]
        for value in x.get("evidence_ranges", [])
    ]
    result["sha256"] = sha(body)
    result["summary"] = semantic["summary"]
    result["tags"] = semantic["tags"]
    return result


def apply_quality(
    workspace: Path, *, phase_a: str, state: str, tasks: dict,
    destination: str,
) -> dict:
    from phase_b_contract import checked_b
    marker, catalog, base = checked_b(
        workspace, root=phase_a,
        stage="B-coverage" if phase_a == "okf-v4/b-source-audited" else "B-source")
    entries = validate_tasks(tasks, catalog, phase_a)
    files: dict[str, bytes] = {}
    next_concepts: list[dict] = []
    old_to_primary: dict[str, str] = {}
    allocated: set[str] = set()
    old_knowledge: dict[str, dict] = {}
    for c in catalog["concepts"]:
        for ki in c["knowledge_items"]:
            if ki["id"] in old_knowledge:
                raise ValueError("Duplicate source Knowledge Item before quality stage.")
            old_knowledge[ki["id"]] = ki

    for item in entries:
        original = next(c for c in catalog["concepts"] if c["id"] == item["id"])
        initial = summary(workspace, state, item)
        review = json.loads(safe_path(
            workspace, f"{state}/reviews/{item['key']}.json"
        ).read_text(encoding="utf-8"))
        action, prepared = quality_parts(review, item)
        if action == "keep":
            body = (base / original["path"]).read_bytes()
            records = [(original["id"], original["title"], original["path"],
                        body, list(original["knowledge_item_ids"]), initial)]
        else:
            records = []
            for n, (part, body, sem) in enumerate(prepared):
                title = part["title"]
                ident = original["id"] if n == 0 else f"{original['id']}--p{n+1:02d}"
                # Preserve the original ID/path on the first child so existing
                # references survive split and rewrite. New children get slugs.
                path = original["path"] if n == 0 else (
                    posixpath.dirname(original["path"]) + "/" + slugify(title) + ".md"
                )
                records.append((ident, title, path, body, part["knowledge_item_ids"], sem))
        for ident, title, path, body, ids, semantic in records:
            if path.casefold() in allocated or path.endswith("/index.md"):
                raise ValueError("Quality split/rewrite introduced a path collision.")
            allocated.add(path.casefold())
            files[path] = body
            entity = _unit(original, ident, title, body, ids, semantic)
            entity["path"] = path
            entity["origin_id"] = original["id"]
            next_concepts.append(entity)
        old_to_primary[original["id"]] = original["id"]

    new_knowledge = {ki["id"]: ki for c in next_concepts for ki in c["knowledge_items"]}
    if old_knowledge != new_knowledge or sum(len(c["knowledge_items"]) for c in next_concepts) != len(old_knowledge):
        raise ValueError("Quality phase violated source Knowledge Item coverage/content.")
    for doc in catalog["documents"]:
        data = (base / doc["source_snapshot"]).read_bytes()
        files[doc["source_snapshot"]] = data
    origin_hash = catalog["origin_phase_a_sha256"]
    result = {
        "schema": B_SCHEMA, "stage": "B-draft",
        "origin_phase_a_sha256": origin_hash,
        "source_coverage_sha256": catalog.get("source_coverage_sha256"),
        "documents": [
            {**doc, "concept_ids": [c["id"] for c in next_concepts if c["document_id"] == doc["id"]]}
            for doc in catalog["documents"]
        ],
        "concepts": next_concepts,
        "aliases": old_to_primary,
    }
    files["catalog.json"] = encode(result)
    files["draft.json"] = encode({
        "schema": B_SCHEMA, "status": "reviewed",
        "catalog_sha256": sha(files["catalog.json"]),
        "concept_count": len(next_concepts),
        "knowledge_item_count": len(old_knowledge),
    })
    snapshot(
        workspace, destination, files, "draft.json",
        protected_inputs=("okf-v4/phase-a", phase_a, state),
    )
    return {"status": "ok", "draft": destination, "concept_count": len(next_concepts),
            "reviewed_concepts": len(entries), "split_children": len(next_concepts) - len(entries)}
