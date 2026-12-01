"""Migrate task-bound Phase-B quality checkpoints; dry-run unless --apply."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile

import yaml

from migrate_v3 import safe_path
from phase_b_contract import checked_b
from refine_b import _UniqueKeySafeLoader, encode, markdown, quality_parts, validate_tasks

ROOT = "okf-v4/b-source-repaired"
STATE = "okf-v4/state-b"


def convert(review: object, task: dict) -> dict:
    if not isinstance(review, dict):
        raise ValueError("Review is not a JSON object.")
    if "id" not in review:
        quality_parts(review, task)
        return review
    if set(review) != {"id", "action", "reason", "parts"}:
        raise ValueError("Unexpected legacy review fields.")
    if review["id"] not in (task["id"], task["key"]):
        raise ValueError("Legacy review ID matches neither task ID nor exact checkpoint key.")
    if not isinstance(review["parts"], list):
        raise ValueError("Invalid legacy parts.")
    parts = []
    for part in review["parts"]:
        if not isinstance(part, dict) or set(part) != {
            "title", "markdown", "knowledge_item_ids", "summary", "tags"
        }:
            raise ValueError("Invalid legacy replacement fields.")
        title, raw = part["title"], part["markdown"]
        markdown(title, raw)
        # markdown() already validates the header, duplicate fields and title.
        lines = raw.splitlines(keepends=True)
        end = next(i for i, line in enumerate(lines[1:], 1) if line.rstrip("\r\n") == "---")
        meta = yaml.load("".join(lines[1:end]), Loader=_UniqueKeySafeLoader)
        extra = {k: v for k, v in meta.items() if k not in ("type", "title")}
        converted = {k: v for k, v in part.items() if k != "markdown"}
        converted.update(type=meta["type"], body="".join(lines[end+1:]))
        if extra:
            converted["metadata"] = extra
        parts.append(converted)
    result = {"action": review["action"], "reason": review["reason"], "parts": parts}
    quality_parts(result, task)
    # Reject anything that would lose metadata during JSON serialization.
    encoded = encode(result)
    if json.loads(encoded) != result:
        raise ValueError("Cannot preserve legacy metadata as JSON.")
    return result


def atomic_write(path: Path, data: bytes) -> None:
    fd, name = tempfile.mkstemp(prefix=".quality-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def migrate(workspace: Path, *, apply: bool = False) -> dict:
    workspace = workspace.resolve()
    _, catalog, _ = checked_b(workspace, root=ROOT, stage="B-source")
    tasks_path = safe_path(workspace, STATE + "/inventory-tasks.json")
    tasks = validate_tasks(json.loads(tasks_path.read_text(encoding="utf-8")), catalog, ROOT)
    changes = []
    report = {"checked": len(tasks), "unchanged": 0, "migratable": 0,
              "invalid": 0, "missing": 0, "examples": []}
    for task in tasks:
        relative = f"{STATE}/reviews/{task['key']}.json"
        path = safe_path(workspace, relative, must_exist=False)
        if not path.exists():
            report["missing"] += 1
            continue
        if not path.is_file():
            raise ValueError(f"Unsafe review checkpoint: {path}")
        original = path.read_bytes()
        try:
            review = json.loads(original.decode("utf-8"))
            converted = convert(review, task)
        except (ValueError, TypeError, UnicodeError, yaml.YAMLError) as exc:
            report["invalid"] += 1
            reason = str(exc)
            changes.append((path, original, None, reason))
            if len(report["examples"]) < 30:
                report["examples"].append({"key": task["key"], "reason": reason})
        else:
            if "id" not in review:
                report["unchanged"] += 1
            else:
                report["migratable"] += 1
                changes.append((path, original, encode(converted), "migrated"))
    report["status"] = "needs_regeneration" if report["invalid"] or report["missing"] else "ok"
    if apply and changes:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup = safe_path(workspace, f"{STATE}/quality-review-backups/{stamp}/manifest.json",
                           must_exist=False).parent
        backup.mkdir(parents=True, exist_ok=False)
        manifest = []
        # Back up all affected originals before changing any checkpoint.
        for path, original, replacement, reason in changes:
            if path.read_bytes() != original:
                raise ValueError(f"Review changed since inspection: {path}")
            target = backup / path.name
            target.write_bytes(original)
            manifest.append({"original": path.relative_to(workspace).as_posix(),
                             "backup": target.relative_to(workspace).as_posix(),
                             "action": "migrate" if replacement is not None else "quarantine",
                             "reason": reason})
        (backup / "manifest.json").write_bytes(encode({"files": manifest}))
        for path, original, replacement, _ in changes:
            if path.read_bytes() != original:
                raise ValueError(f"Review changed since inspection: {path}")
            if replacement is None:
                path.unlink()
            else:
                atomic_write(path, replacement)
        report["backup"] = str(backup)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path("."))
    parser.add_argument("--apply", action="store_true",
                        help="Back up originals, migrate valid reviews, quarantine invalid ones.")
    args = parser.parse_args()
    print(json.dumps(migrate(args.workspace, apply=args.apply), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
