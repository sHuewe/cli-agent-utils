"""Reject reviews/checkpoints for a different source snapshot or scope."""
import json
import sys


def validate(payload):
    review = payload["output"]
    snapshot = payload["inputs"]["snapshot"]
    if review["snapshot_id"] != snapshot["snapshot_id"]:
        return {"valid": False, "error": "Snapshot ID mismatch; use the current immutable input snapshot ID."}
    score, category, gate = review["score"], review["category"], review["gate"]
    if snapshot["manifest"]["global_review"]:
        if type(score) is not int or not 0 <= score <= 100:
            return {"valid": False, "error": "A full review requires an integer score."}
        expected = "A" if score < 40 else "B" if score < 60 else "C" if score < 80 else "D"
        if category != expected or gate == "NOT_ASSESSED":
            return {"valid": False, "error": "Full-review category or deployment gate does not match the rubric."}
    elif score is not None or category is not None or gate != "NOT_ASSESSED":
        return {"valid": False, "error": "A scoped review cannot assign a global score, category or deployment gate."}
    return {"valid": True}


if __name__ == "__main__":
    print(json.dumps(validate(json.load(sys.stdin))))
