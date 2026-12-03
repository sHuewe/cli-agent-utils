"""Migrate active, source-bound verification checkpoints (dry-run by default)."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from migrate_quality_reviews import atomic_write
from migrate_v3 import safe_path
from refine_b import encode
from repair_b import STATE, SOURCES, TARGETS, _validated, _task_map, verification_verdict


def convert(value: object, task: dict) -> dict:
    if not isinstance(value, dict):
        raise ValueError("Verification must be an object.")
    if "status" not in value:
        verification_verdict(value, task)
        return value
    if set(value) != {"id", "status", "missing_item_ids", "warnings"}:
        raise ValueError("Unexpected legacy verification fields.")
    if value["status"] not in ("ok", "needs_revision"):
        raise ValueError("Unknown legacy verification status.")
    result = {k: v for k, v in value.items() if k != "status"}
    verdict = verification_verdict(result, task)
    # A legacy failure with no findings cannot safely become a success.
    if value["status"] == "needs_revision" and verdict["status"] == "ok":
        raise ValueError("Legacy failure lacks actionable findings; reverify.")
    # An inconsistent success with real findings is always a failure.
    return result


def migrate(workspace: Path, *, apply: bool = False) -> dict:
    workspace = workspace.resolve()
    stages = [("final", *SOURCES[1])]
    stages += [(f"repair-{n}", *TARGETS[n]) for n in (1, 2)]
    changes = []
    report = {"checked": 0, "unchanged": 0, "migratable": 0,
              "invalid": 0, "initial_missing": 0, "examples": []}
    for scope, root, stage in stages:
        directory = safe_path(workspace, root, must_exist=False)
        if scope != "final" and not directory.exists():
            continue
        _, catalog, _ = _validated(workspace, root, stage)
        for task in _task_map(catalog, root).values():
            relative = f"{STATE}/{scope}/verification/{task['key']}.json"
            path = safe_path(workspace, relative, must_exist=False)
            if not path.exists():
                # Later rounds intentionally verify only selected concepts.
                if scope == "final":
                    report["initial_missing"] += 1
                continue
            if not path.is_file():
                raise ValueError(f"Unsafe verification checkpoint: {path}")
            original = path.read_bytes()
            report["checked"] += 1
            try:
                value = json.loads(original.decode("utf-8"))
                converted = convert(value, task)
            except (ValueError, TypeError, UnicodeError) as exc:
                report["invalid"] += 1
                reason = str(exc)
                changes.append((relative, path, original, None, reason))
                if len(report["examples"]) < 30:
                    report["examples"].append({"path": relative, "reason": reason})
            else:
                if "status" not in value:
                    report["unchanged"] += 1
                else:
                    report["migratable"] += 1
                    changes.append((relative, path, original, encode(converted), "migrated"))
    report["status"] = ("needs_regeneration" if report["invalid"] or report["initial_missing"]
                        else "ok")
    if apply and changes:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup = safe_path(workspace, f"{STATE}/verification-backups/{stamp}/manifest.json",
                           must_exist=False).parent
        backup.mkdir(parents=True, exist_ok=False)
        manifest = []
        # Back up all originals before modifying any checkpoint. Stage
        # directories distinguish equal keys reused in different rounds.
        for relative, path, original, replacement, reason in changes:
            if path.read_bytes() != original:
                raise ValueError(f"Verification changed during migration: {path}")
            suffix = Path(relative).relative_to(STATE)
            target = backup / suffix
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(original)
            manifest.append({"original": relative,
                             "backup": target.relative_to(workspace).as_posix(),
                             "action": "migrate" if replacement is not None else "quarantine",
                             "reason": reason})
        (backup / "manifest.json").write_bytes(encode({"files": manifest}))
        for _, path, original, replacement, _ in changes:
            if path.read_bytes() != original:
                raise ValueError(f"Verification changed during migration: {path}")
            if replacement is None:
                path.unlink()
            else:
                atomic_write(path, replacement)
        report["backup"] = str(backup)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path("."))
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    print(json.dumps(migrate(args.workspace, apply=args.apply), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
