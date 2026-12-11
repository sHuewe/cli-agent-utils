"""Read-only, task-local validation for the source-knowledge flows."""
from __future__ import annotations

import json
import sys

from pipeline import item_rows, validate_section, validate_topic_proposal
from documentation_structure import validate_chapters, validate_abstract, validate_abstract_part


def validate(mode: str, envelope: dict) -> dict:
    task = envelope["item"]
    output = envelope["output"]
    if mode.startswith("docs-global-"):
        from global_outline import validate as validate_global
        try:
            validate_global(mode, output, task)
        except ValueError as exc:
            return {"valid": False, "error": str(exc)[:4096] or "Invalid proposal."}
        return {"valid": True}
    if mode not in {"extract", "review", "topics", "write", "section-review", "docs-chapters", "docs-abstract-part", "docs-abstract"}:
        raise ValueError(f"Unknown source-knowledge validator mode: {mode}")
    try:
        if mode == "extract":
            item_rows(output, task)
        elif mode == "review":
            # "unresolved" is an intentional negative review outcome: keep it
            # for Phase B's targeted review rounds, rather than forcing "ok".
            if output["status"] == "ok":
                # Review tasks bind the same path and source line bounds as
                # scan tasks, but do not carry the source hash. The hash is
                # only copied into returned rows, which are discarded here.
                # Collection still uses the actual immutable scan task/hash.
                item_rows({"items": output["items"]}, {**task, "source_sha256": None})
        elif mode == "topics":
            validate_topic_proposal(output, task)
        elif mode == "docs-chapters":
            validate_chapters(output, task)
        elif mode == "docs-abstract-part":
            validate_abstract_part(output, task)
        elif mode == "docs-abstract":
            validate_abstract(output, task)
        else:
            validate_section(output, task, review=(mode == "section-review"))
    except ValueError as exc:
        return {"valid": False, "error": str(exc)[:4096] or "Invalid proposal."}
    return {"valid": True}


if __name__ == "__main__":
    print(json.dumps(validate(sys.argv[1], json.load(sys.stdin)), ensure_ascii=True))
