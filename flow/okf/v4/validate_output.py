"""Read-only, task-local validation of OKF v4 model outputs."""
from __future__ import annotations

import json
from pathlib import Path
import sys

from apply_merges import validate_merge_proposal
from migrate_v3 import safe_path
from publish_indexes import validate_link_proposal
from refine_b import quality_parts, sha, validate_summary
from repair_b import validate_repair_proposal, verification_verdict
from source_repair import validate_source_repair
from theme_hierarchy import validate_groups
from navigation_tree import validate_refinement, validate_descriptions, validate_tree


def validate(mode: str, envelope: dict, workspace: Path) -> dict:
    task = envelope["item"]
    output = envelope["output"]
    checks = {
        "source-repair": validate_source_repair,
        "summary": validate_summary,
        "quality": quality_parts,
        "merge": validate_merge_proposal,
        "verification": verification_verdict,
        "links": validate_link_proposal,
        "repair": validate_repair_proposal,
        "theme-groups": validate_groups,
        "navigation-refinement": validate_refinement,
        "navigation-descriptions": validate_descriptions,
        "navigation-tree": validate_tree,
    }
    check = checks[mode]
    if mode == "repair":
        # I/O failures indicate an invalid workspace, not a bad LLM response.
        current = safe_path(workspace, task["path"]).read_bytes()
        task = {**task, "sha256": sha(current),
                "knowledge_item_ids": [ki["id"] for ki in task["knowledge_items"]]}
    try:
        check(output, task)
    except ValueError as exc:
        return {"valid": False, "error": str(exc)[:4096] or "Invalid proposal."}
    return {"valid": True}


if __name__ == "__main__":
    print(json.dumps(validate(sys.argv[1], json.load(sys.stdin), Path.cwd()),
                     ensure_ascii=True))
