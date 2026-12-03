"""Verification findings are the only authoritative model verdict."""
import json
from pathlib import Path
import sys

import pytest

V4 = Path(__file__).resolve().parents[1] / "flow/okf/v4"
sys.path.insert(0, str(V4))
from repair_b import verification_verdict
from migrate_verification import convert

TASK = {"id":"example:concept","knowledge_items":[{"id":"example:k001"}]}
BASE = {"id":TASK["id"],"missing_item_ids":[],"warnings":[]}


@pytest.mark.parametrize("missing,warnings,expected",[
    ([],[],"ok"),
    (["example:k001"],[],"needs_revision"),
    ([],["Unsupported claim."],"needs_revision"),
    (["example:k001"],["Unsupported claim."],"needs_revision"),
])
def test_verdict_is_derived(missing,warnings,expected):
    value={**BASE,"missing_item_ids":missing,"warnings":warnings}
    assert verification_verdict(value,TASK)["status"]==expected
    import jsonschema
    schema=json.loads((V4/"schemas/final-verification.schema.json").read_text())
    jsonschema.validate(value,schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**value,"status":expected},schema)


@pytest.mark.parametrize("change",[
    {"id":"wrong"},
    {"status":"ok"},
    {"missing_item_ids":["unknown"]},
    {"missing_item_ids":["example:k001","example:k001"]},
    {"warnings":["   "]},
    {"warnings":["x"]},
    {"warnings":"not a list"},
])
def test_invalid_findings_fail_closed(change):
    with pytest.raises(ValueError):
        verification_verdict({**BASE,**change},TASK)


def test_legacy_ok_with_findings_is_never_certified():
    result=convert({**BASE,"status":"ok","warnings":["Material distortion."]},TASK)
    assert verification_verdict(result,TASK)["status"]=="needs_revision"


def test_legacy_consistent_success_and_failure_preserved():
    assert convert({**BASE,"status":"ok"},TASK)==BASE
    value={**BASE,"missing_item_ids":["example:k001"]}
    assert convert({**value,"status":"needs_revision"},TASK)==value
    assert convert(value,TASK)==value
    with pytest.raises(ValueError,match="lacks actionable"):
        convert({**BASE,"status":"needs_revision"},TASK)
