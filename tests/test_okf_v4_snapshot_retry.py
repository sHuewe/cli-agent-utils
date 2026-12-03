"""Retry Windows snapshot publication and validate the safe merge continuation."""
from pathlib import Path
import sys
import tomllib

import pytest

V4 = Path(__file__).resolve().parents[1] / "flow/okf/v4"
sys.path.insert(0, str(V4))
import refine_b
from prepare_resume_b import continuation


def locked(code=5):
    exc = PermissionError("temporarily locked")
    exc.winerror = code
    return exc


def publish(root, value):
    refine_b.snapshot(
        root, "okf-v4/b-merged", {"merged.json": value, "concept.md": value},
        "merged.json", protected_inputs=("okf-v4/phase-a", "okf-v4/state-b"),
    )


@pytest.mark.parametrize("code", [5, 32, 33])
def test_retry_windows_access_codes(monkeypatch, code):
    calls, delays = [], []
    def operation():
        calls.append(1)
        if len(calls) < 3:
            raise locked(code)
    monkeypatch.setattr(refine_b.time, "sleep", delays.append)
    refine_b._retry_windows_access(operation)
    assert len(calls) == 3
    assert delays == [0.25, 0.5]


def test_retry_is_bounded_and_other_errors_fail_immediately(monkeypatch):
    delays = []
    monkeypatch.setattr(refine_b.time, "sleep", delays.append)
    def always_locked():
        raise locked()
    with pytest.raises(PermissionError):
        refine_b._retry_windows_access(always_locked)
    assert sum(delays) == 30
    delays.clear()
    def other():
        raise PermissionError("ordinary permission failure")
    with pytest.raises(PermissionError):
        refine_b._retry_windows_access(other)
    assert delays == []


def test_publish_retries_both_renames_and_backup_cleanup(tmp_path, monkeypatch):
    publish(tmp_path, b"old")
    original_replace = refine_b.os.replace
    original_remove = refine_b.shutil.rmtree
    calls, removals = {}, []
    monkeypatch.setattr(refine_b.time, "sleep", lambda _: None)
    def replace(src, dst):
        key = Path(dst).name
        calls[key] = calls.get(key, 0) + 1
        if calls[key] == 1:
            raise locked()
        original_replace(src, dst)
    def remove(path):
        removals.append(path)
        if len(removals) == 1:
            (path / "concept.md").unlink()
            raise locked(32)
        original_remove(path)
    monkeypatch.setattr(refine_b.os, "replace", replace)
    monkeypatch.setattr(refine_b.shutil, "rmtree", remove)
    publish(tmp_path, b"new")
    root = tmp_path / "okf-v4"
    assert (root / "b-merged/concept.md").read_bytes() == b"new"
    assert not (root / ".b-merged.previous").exists()
    assert calls == {".b-merged.previous": 2, "b-merged": 2}
    assert len(removals) == 2


def test_failed_publication_retries_rollback_and_restores_old_tree(tmp_path, monkeypatch):
    publish(tmp_path, b"old")
    original_replace = refine_b.os.replace
    rollback = []
    monkeypatch.setattr(refine_b.time, "sleep", lambda _: None)
    def replace(src, dst):
        src = Path(src)
        if src.name.startswith(".phase-b-"):
            raise locked()
        if src.name == ".b-merged.previous":
            rollback.append(1)
            if len(rollback) == 1:
                raise locked(33)
        original_replace(src, dst)
    monkeypatch.setattr(refine_b.os, "replace", replace)
    with pytest.raises(PermissionError, match="temporarily locked"):
        publish(tmp_path, b"new")
    root = tmp_path / "okf-v4"
    assert (root / "b-merged/concept.md").read_bytes() == b"old"
    assert not (root / ".b-merged.previous").exists()
    assert not list(root.glob(".phase-b-*"))
    assert len(rollback) == 2


def test_failed_rollback_preserves_backup_and_original_error(tmp_path, monkeypatch):
    publish(tmp_path, b"old")
    original_replace = refine_b.os.replace
    monkeypatch.setattr(refine_b.time, "sleep", lambda _: None)
    def replace(src, dst):
        if Path(src).name.startswith(".phase-b-"):
            raise locked()
        if Path(src).name == ".b-merged.previous":
            raise PermissionError("rollback blocked")
        original_replace(src, dst)
    monkeypatch.setattr(refine_b.os, "replace", replace)
    with pytest.raises(PermissionError, match="temporarily locked") as info:
        publish(tmp_path, b"new")
    assert any("Rollback failed" in note for note in info.value.__notes__)
    assert (tmp_path / "okf-v4/.b-merged.previous/concept.md").read_bytes() == b"old"


def test_continuation_is_exact_canonical_suffix():
    source = (V4 / "phase-b.toml").read_text(encoding="utf-8")
    main = tomllib.loads(source)
    resumed = tomllib.loads(continuation(source))
    boundary = next(i for i, step in enumerate(main["steps"]) if step["id"] == "apply_merges")
    assert resumed["steps"] == main["steps"][boundary:]
    assert resumed["result"] == main["result"]
    assert resumed["steps"][0]["json_inputs"]["groups"]["path"] == "okf-v4/state-b/merge-candidates.json"
    assert resumed["steps"][-1]["id"] == "complete_b"


def test_continuation_rejects_references_to_omitted_steps():
    source = (V4 / "phase-b.toml").read_text(encoding="utf-8")
    source = source.replace('result = "steps.complete_b.output"', 'result = "steps.quality_review.output"')
    with pytest.raises(ValueError, match="omitted step"):
        continuation(source)


@pytest.mark.parametrize("start,step_id", [
    ("merge","apply_merges"), ("verification","initial_verification_tasks"),
    ("repair-1","repair_candidates_1"), ("repair-2","repair_candidates_2"),
])
def test_each_resume_boundary_is_exact_suffix(start,step_id):
    source=(V4/"phase-b.toml").read_text(encoding="utf-8")
    main=tomllib.loads(source)
    resumed=tomllib.loads(continuation(source,start))
    boundary=next(i for i,step in enumerate(main["steps"]) if step["id"]==step_id)
    assert resumed["steps"]==main["steps"][boundary:]
    assert resumed["result"]==main["result"]


def test_unknown_resume_boundary_rejected():
    with pytest.raises(ValueError,match="Unknown continuation boundary"):
        continuation((V4/"phase-b.toml").read_text(encoding="utf-8"),"verify_final")
