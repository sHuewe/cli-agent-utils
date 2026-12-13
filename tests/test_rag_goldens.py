"""Static and deterministic regression checks for the RAG golden flow.

No network, model, or external package required besides pytest (repository CI).
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import tomllib

import pytest

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "flow/rag/generate_goldens"
sys.path.insert(0, str(BASE / "scripts"))
from export import (
    make_golden, export, read_json, planned_variant_ids, question_is_about_sources, question_dedup_key, MAX_JSON_BYTES,
    MAX_REGISTRY_MANIFEST_BYTES, MAX_REGISTRY_BATCH_BYTES,
)  # noqa: E402


def config(path: Path) -> dict:
    with path.open("rb") as handle:
        return tomllib.load(handle)


def test_flow_paths_and_prompt_variable_bindings():
    paths = [BASE / "flow.toml", *sorted((BASE / "flows").glob("*.toml"))]
    assert len(paths) >= 10
    for path in paths:
        flow = config(path)
        assert flow["version"] == 1
        seen = set()
        for step in flow["steps"]:
            assert step["id"] not in seen, (path, step["id"])
            seen.add(step["id"])
            assert sum(kind in step for kind in (
                "flow", "prompt_file", "json_operation", "filesystem_operation"
            )) == 1, (path, step["id"])
            if "flow" in step:
                assert (ROOT / step["flow"]).is_file(), step
            if "prompt_file" in step:
                prompt = ROOT / step["prompt_file"]
                assert prompt.is_file(), (path, step["id"])
                placeholders = set(re.findall(
                    r"\{\{var:([A-Za-z_][A-Za-z0-9_]*)\}\}",
                    prompt.read_text(encoding="utf-8")
                ))
                # The flow validator rejects both missing and UNUSED
                # [steps.vars] entries; check the exact contract, not just
                # whether all placeholders happen to be defined.
                declared = set(step.get("vars", {}))
                assert declared == placeholders, (
                    path, step["id"], "missing", sorted(placeholders - declared),
                    "unused", sorted(declared - placeholders),
                )
            if "json_operation" in step:
                kind = step["json_operation"]["kind"]
                assert kind in {"batch", "batch_arrays"}
                assert 1 <= step["json_operation"]["batch_size"] <= 5
                assert step["json_operation"]["max_batch_bytes"] <= 32000
            for data in step.get("json_inputs", {}).values():
                if "iterate" in data:
                    assert data["iterate"].startswith(("input.", "item."))
                    assert data["iterate"].endswith("[]")


def test_design_scales_by_document_and_section():
    root = config(BASE / "flow.toml")
    steps = {step["id"]: step for step in root["steps"]}
    assert steps["inventory"]["filesystem_operation"]["kind"] == "inventory"
    assert steps["inventory"]["filesystem_operation"]["stable_slugs"]
    assert steps["analyze_documents"]["foreach"] == "steps.inventory.output.files"
    assert steps["global_topics"]["input"]["document_results"] == (
        "${steps.analyze_documents.output.iterations}"
    )
    analyzer = config(BASE / "flows/analyze-document.toml")
    by_id = {step["id"]: step for step in analyzer["steps"]}
    sectioner = by_id["sections"]["filesystem_operation"]
    assert sectioner["kind"] == "markdown_sections"
    assert 8000 <= sectioner["target_chars"] <= 12000
    assert sectioner["max_sections"] == 512
    assert by_id["section_topics"]["foreach"] == "steps.sections.output.sections"
    assert by_id["section_topics"]["flow"].endswith("/scan-section.toml")
    assert by_id["direct_topics"]["flow"] == by_id["section_topics"]["flow"]
    assert by_id["section_topics"]["input"]["output_file"] == (
        "scan-${item.id}.json"
    )
    assert analyzer["result"] == "steps.profile_inventory.output"
    assert "result_fallback" not in analyzer
    assert by_id["direct_topics"]["input"]["output_file"] == "profiles/direct.json"
    assert by_id["profile_inventory"]["filesystem_operation"]["kind"] == "inventory"
    assert by_id["profile_inventory"]["filesystem_operation"]["recursive"] is False
    document_reduction = config(BASE / "flows/reduce-document.toml")
    assert document_reduction["result"] == "steps.reduce.output"
    assert not any(step["id"] == "profile" for step in document_reduction["steps"])
    assert document_reduction["steps"][0]["json_operation"] == {
        "kind": "batch_arrays",
        "input": "merges",
        "array_paths": ["/topics", "/warnings"],
        "batch_size": 4,
        "max_batch_bytes": 30000,
        "target_fragment_bytes": 12000,
    }
    reduced = document_reduction["steps"][-1]
    assert reduced["foreach"] == "steps.reduce_batches.output.batches"
    assert "/profiles/reduced-" in reduced["output"]
    assert reduced["overwrite_output"] is False
    global_flow = config(BASE / "flows/global-topics.toml")
    global_steps = {step["id"]: step for step in global_flow["steps"]}
    assert global_steps["profile_batches"]["json_inputs"]["profiles"]["iterate"] == (
        "input.document_results[].output.files[]"
    )
    assert global_steps["profile_batches"]["json_inputs"]["profiles"]["path"] == (
        "${each.path}"
    )
    assert "registry" not in global_steps
    assert global_steps["batch_reduce2"]["flow"].endswith("/batch-reduce2.toml")
    assert global_steps["reduce3"]["foreach"] == "steps.batch_reduce2.output.batches"
    assert global_steps["registry_batches"]["flow"].endswith("/batch-reduce3.toml")
    final = config(BASE / "flows/batch-reduce2.toml")["steps"][0]
    assert final["json_operation"] == {
        "kind": "batch_arrays", "input": "summaries",
        "array_paths": ["/groups", "/warnings"],
        "target_fragment_bytes": 5000,
        "batch_size": 2, "max_batch_bytes": 12000
    }
    assert final["json_inputs"]["summaries"]["iterate"] == "input.batches[]"
    assert final["json_inputs"]["summaries"]["path"].endswith("reduce2-${each.id}.json")
    registry = config(BASE / "flows/batch-reduce3.toml")["steps"][0]
    assert registry["json_inputs"]["summaries"]["path"].endswith(
        "reduce3-${each.id}.json"
    )
    shard = config(BASE / "flows/process-registry-batch.toml")
    assert shard["steps"][0]["workspace_access"] == "none"
    assert shard["steps"][0]["vars"]["batch"] == "${input.batch}"
    assert shard["steps"][1]["foreach"] == "steps.registry.output.groups"
    assert root["steps"][-1]["foreach"] == "steps.global_topics.output.batches"


def fixture(tmp_path: Path):
    docs = tmp_path / "doctrines"
    docs.mkdir()
    files = {
        "a.md": "# Gateway\nA gateway validates bearer tokens before routing requests.\n",
        "b.md": "# Policy\nThe policy rejects requests missing authentication tokens.\n",
    }
    for name, value in files.items():
        (docs / name).write_text(value, encoding="utf-8")
    group = {
        "id": "b0001-g0001", "topic": "authentication", "relation": "constraint",
        "sources": [
            {"path": "doctrines/a.md", "start_line": 2, "end_line": 2,
             "claim": "The gateway validates bearer tokens"},
            {"path": "doctrines/b.md", "start_line": 2, "end_line": 2,
             "claim": "Missing tokens are rejected"}
        ]
    }
    draft = {
        "status": "ok", "group_id": "b0001-g0001",
        "question": "What does the gateway do with authentication tokens?",
        "expected_output": "The gateway validates tokens and rejects requests lacking them.",
        "category": "multi_document", "difficulty": "hard",
        "evidence": [
            {"path": "doctrines/a.md",
             "quote": "gateway validates bearer tokens",
             "start_line": 2, "end_line": 2, "supports": "validation"},
            {"path": "doctrines/b.md",
             "quote": "policy rejects requests missing authentication tokens",
             "start_line": 2, "end_line": 2, "supports": "rejection"}
        ],
        "necessity": {"without_first": "gateway behavior missing",
                      "without_second": "missing token rejection missing"}
    }
    review = {
        "status": "accepted", "group_id": "b0001-g0001", "reason": "Both sources required",
        "checks": {"grounded": True, "both_documents_necessary": True,
                   "unambiguous": True, "no_source_leakage": True}
    }
    return group, draft, review


def test_golden_validation_rejects_bad_quotes_and_unapproved_reviews(tmp_path):
    group, draft, review = fixture(tmp_path)
    assert make_golden(tmp_path, group, draft, review, {})
    incorrect = json.loads(json.dumps(draft))
    incorrect["evidence"][0]["quote"] = "invented substring"
    assert make_golden(tmp_path, group, incorrect, review, {}) is None
    incorrect = json.loads(json.dumps(draft))
    incorrect["evidence"][1]["path"] = "doctrines/a.md"
    assert make_golden(tmp_path, group, incorrect, review, {}) is None
    wrong_review = json.loads(json.dumps(review))
    wrong_review["checks"]["both_documents_necessary"] = False
    assert make_golden(tmp_path, group, draft, wrong_review, {}) is None


def test_export_two_source_goldens(tmp_path):
    group, draft, review = fixture(tmp_path)
    state = tmp_path / "rag-goldens/state"
    (state / "topics").mkdir(parents=True)
    (state / "topics/batch-registry.json").write_text(
        json.dumps({"batches": [{"id": "b0001", "items": [
            {"status": "ok", "groups": [], "warnings": []}
        ]}]}),
        encoding="utf-8"
    )
    (state / "topics/registry-b0001.json").write_text(
        json.dumps({"status": "ok", "groups": [group], "warnings": []}),
        encoding="utf-8"
    )
    (state / "draft-b0001-g0001.json").write_text(json.dumps(draft), encoding="utf-8")
    (state / "review-b0001-g0001.json").write_text(json.dumps(review), encoding="utf-8")
    result = export(tmp_path)
    assert result["accepted"] == 1
    exported = json.loads((tmp_path / "rag-goldens/goldens.json").read_text())
    assert len(exported[0]["sources"]) == 2
    assert all(len(source["sha256"]) == 64 for source in exported[0]["sources"])
    simple = json.loads((tmp_path / "rag-goldens/deepeval-goldens.json").read_text())
    assert simple[0]["input"] == draft["question"]
    assert simple[0]["expected_output"] == draft["expected_output"]
    assert simple[0]["additional_metadata"] == {
        "golden_id": "b0001-g0001",
        "required_sources": ["doctrines/a.md", "doctrines/b.md"],
    }
    assert "context" not in simple[0]
    assert "retrieval_context" not in simple[0]
    with pytest.raises(ValueError, match="Refusing symlink"):
        link = tmp_path / "doctrines/link.md"
        link.symlink_to(tmp_path / "doctrines/a.md")
        group["sources"][0]["path"] = "doctrines/link.md"
        draft["evidence"][0]["path"] = "doctrines/link.md"
        make_golden(tmp_path, group, draft, review, {})


def test_empty_registry_exports_empty_benchmark(tmp_path):
    root = tmp_path / "rag-goldens"
    state = root / "state/topics"
    state.mkdir(parents=True)
    (state / "batch-registry.json").write_text(
        json.dumps({"batches": [{"id": "b0001", "items": []}]}),
        encoding="utf-8"
    )
    (state / "registry-b0001.json").write_text(
        json.dumps({"status": "ok", "groups": [], "warnings": []}),
        encoding="utf-8"
    )
    # Stale output must be overwritten by legitimate zero-result export.
    (root / "goldens.json").write_text('[{"old": true}]', encoding="utf-8")
    assert export(tmp_path)["accepted"] == 0
    assert json.loads((root / "goldens.json").read_text()) == []
    assert json.loads((root / "deepeval-goldens.json").read_text()) == []
    # Equivalent user-provided output spellings must resolve consistently.
    assert export(tmp_path, "./rag-goldens")["total_groups"] == 0


def test_registry_shards_required_and_no_cross_shard_id_collision(tmp_path):
    root = tmp_path / "rag-goldens"
    state = root / "state/topics"
    state.mkdir(parents=True)
    (state / "batch-registry.json").write_text(
        json.dumps({"batches": [{"id": "b0001", "items": []},
                                 {"id": "b0002", "items": []}]}),
        encoding="utf-8"
    )
    (state / "registry-b0001.json").write_text(
        json.dumps({"status": "ok", "groups": [], "warnings": []}),
        encoding="utf-8"
    )
    with pytest.raises(FileNotFoundError):
        export(tmp_path)  # Missing shard must fail, not produce empty output.
    assert not (root / "goldens.json").exists()
    (state / "registry-b0002.json").write_text(
        json.dumps({"status": "needs_attention", "groups": [], "warnings": []}),
        encoding="utf-8"
    )
    stats = export(tmp_path)
    assert stats["registry_count"] == 2
    assert stats["registry_status"] == "needs_attention"


def test_no_unbounded_document_profile_prompt():
    # Regression: 96 section scans must never produce one LLM prompt containing
    # every reduced profile, even if source chunks were individually bounded.
    flow = config(BASE / "flows/reduce-document.toml")
    assert all(step["id"] != "profile" for step in flow["steps"])
    assert not any(
        "${steps.reduce.output.iterations}" in str(step.get("vars", {}))
        for step in flow["steps"]
    )
    # The global collector consumes per-document manifests as file paths and
    # batches actual JSON source files, not full aggregated foreach output.
    global_steps = config(BASE / "flows/global-topics.toml")["steps"]
    batches = next(step for step in global_steps if step["id"] == "profile_batches")
    assert batches["json_operation"]["max_batch_bytes"] <= 32000
    assert batches["json_inputs"]["profiles"]["iterate"] == (
        "input.document_results[].output.files[]"
    )
    assert batches["json_inputs"]["profiles"]["path"] == "${each.path}"


def test_empty_registry_preserves_upstream_needs_attention(tmp_path):
    root = tmp_path / "rag-goldens"
    state = root / "state/topics"
    state.mkdir(parents=True)
    (state / "batch-registry.json").write_text(
        json.dumps({"batches": [{"id": "b0001", "items": [
            {"status": "needs_attention", "groups": [],
             "warnings": ["Input reduced with incomplete coverage"]}
        ]}]}),
        encoding="utf-8",
    )
    # The final LLM loses the upstream status. The exporter must not.
    (state / "registry-b0001.json").write_text(
        json.dumps({"status": "ok", "groups": [], "warnings": []}),
        encoding="utf-8",
    )
    summary = export(tmp_path)
    assert summary["accepted"] == 0
    assert summary["registry_status"] == "needs_attention"
    assert summary["upstream_incomplete_batches"] == 1
    assert "incomplete coverage" in summary["upstream_warnings"][0]
    assert json.loads((root / "goldens.json").read_text()) == []
    assert json.loads((root / "deepeval-goldens.json").read_text()) == []


def test_upstream_status_remains_incomplete_with_valid_groups(tmp_path):
    group, draft, review = fixture(tmp_path)
    root = tmp_path / "rag-goldens"
    state = root / "state/topics"
    state.mkdir(parents=True)
    (state / "batch-registry.json").write_text(
        json.dumps({"batches": [{"id": "b0001", "items": [
            {"status": "needs_attention", "groups": [], "warnings": []}
        ]}]}),
        encoding="utf-8",
    )
    (state / "registry-b0001.json").write_text(
        json.dumps({"status": "ok", "groups": [group], "warnings": []}),
        encoding="utf-8",
    )
    (root / "state/draft-b0001-g0001.json").write_text(
        json.dumps(draft), encoding="utf-8",
    )
    (root / "state/review-b0001-g0001.json").write_text(
        json.dumps(review), encoding="utf-8",
    )
    result = export(tmp_path)
    assert result["accepted"] == 1
    assert result["registry_status"] == "needs_attention"
    assert result["upstream_incomplete_batches"] == 1


def test_invalid_upstream_status_fails_without_export(tmp_path):
    root = tmp_path / "rag-goldens"
    state = root / "state/topics"
    state.mkdir(parents=True)
    (state / "batch-registry.json").write_text(
        json.dumps({"batches": [{"id": "b0001", "items": [
            {"groups": [], "warnings": []}
        ]}]}),
        encoding="utf-8",
    )
    (state / "registry-b0001.json").write_text(
        json.dumps({"status": "ok", "groups": [], "warnings": []}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="upstream coverage status"):
        export(tmp_path)
    assert not (root / "goldens.json").exists()


def test_empty_registry_prompt_preserves_coverage_status():
    prompt = (BASE / "prompts/05_registry.md").read_text(encoding="utf-8")
    assert "groups=[]" in prompt
    assert "needs_attention" in prompt
    assert "batch.items[]" in prompt
    assert '"status":"ok","groups":[],"warnings":[]}' in prompt
    assert "when every input has status=ok" in prompt


def test_document_consolidation_preserves_upstream_coverage_contract():
    # Both stages share the same prompt: prevent any future revision from
    # turning incomplete scans into an apparently complete document profile.
    merge = config(BASE / "flows/consolidate-document.toml")["steps"]
    reduce = config(BASE / "flows/reduce-document.toml")["steps"]
    merge_step = next(s for s in merge if s["id"] == "merge_batches")
    reduce_step = next(s for s in reduce if s["id"] == "reduce")
    assert merge_step["prompt_file"] == reduce_step["prompt_file"]
    assert merge_step["vars"]["layer"] == "section"
    assert reduce_step["vars"]["layer"] == "final-document-shard"
    prompt = (ROOT / merge_step["prompt_file"]).read_text(encoding="utf-8")
    for required in (
        "batch.items[]",
        "If ANY upstream item has status=needs_attention",
        "even if the current merge succeeds",
        "topics list",
        "Preserve all unresolved upstream warnings",
        "Missing, malformed, or unknown upstream status/warnings",
        "Return status=ok ONLY when every upstream item has status=ok",
        "both",  # Both reduction levels use the same monotonic contract.
    ):
        assert required.casefold() in prompt.casefold()


def test_large_registry_manifest_keeps_per_batch_limits(tmp_path):
    # 200 legal 21-KB batches aggregate to >4 MB. Every individual batch
    # remains below the flow's 24 KB context budget.
    root = tmp_path / "rag-goldens"
    state = root / "state/topics"
    state.mkdir(parents=True)
    single = {"status": "ok", "groups": [], "warnings": [], "note": "x" * 7088}
    batches = []
    for i in range(1, 201):
        bid = f"b{i:04d}"
        batch = {"id": bid, "items": [single, single, single]}
        assert len(json.dumps(
            batch, ensure_ascii=False, separators=(",", ":"),
        ).encode("utf-8")) <= MAX_REGISTRY_BATCH_BYTES
        batches.append(batch)
        (state / f"registry-{bid}.json").write_text(
            json.dumps({"status": "ok", "groups": [], "warnings": []}),
            encoding="utf-8",
        )
    file = state / "batch-registry.json"
    file.write_text(json.dumps({"batches": batches}), encoding="utf-8")
    assert file.stat().st_size > MAX_JSON_BYTES
    assert file.stat().st_size < MAX_REGISTRY_MANIFEST_BYTES
    assert export(tmp_path) == {
        "accepted": 0, "total_groups": 0, "registry_count": 200,
        "registry_status": "ok", "upstream_incomplete_batches": 0,
        "upstream_warnings": [],
    }
    assert json.loads((root / "goldens.json").read_text()) == []
    assert json.loads((root / "deepeval-goldens.json").read_text()) == []
    # Ordinary individual JSON outputs retain their smaller size limit.
    with pytest.raises(ValueError, match="Missing/oversized JSON"):
        read_json(tmp_path, "rag-goldens/state/topics/batch-registry.json")


def test_manifest_and_individual_batch_still_bounded(tmp_path):
    root = tmp_path / "rag-goldens"
    state = root / "state/topics"
    state.mkdir(parents=True)
    manifest = state / "batch-registry.json"
    with manifest.open("wb") as stream:
        stream.truncate(MAX_REGISTRY_MANIFEST_BYTES + 1)
    with pytest.raises(ValueError, match="Missing/oversized JSON"):
        export(tmp_path)
    assert not (root / "goldens.json").exists()

    manifest.write_text(json.dumps({"batches": [{
        "id": "b0001",
        "items": [{"status": "ok", "groups": [], "warnings": [],
                   "note": "x" * MAX_REGISTRY_BATCH_BYTES}],
    }]}), encoding="utf-8")
    with pytest.raises(ValueError, match="Oversized registry input batch"):
        export(tmp_path)
    assert not (root / "goldens.json").exists()



def test_section_scan_is_split_into_bounded_checkpointed_calls():
    analyzer = config(BASE / "flows/analyze-document.toml")
    steps = {s["id"]: s for s in analyzer["steps"]}
    assert steps["sections"]["filesystem_operation"]["target_chars"] == 12000

    scan = config(BASE / "flows/scan-section.toml")
    assert scan["result"] == "steps.assemble.output"
    assert set(scan["inputs"]) == {
        "source", "section", "scan_id", "output_kind", "profile_path",
        "output_file",
    }
    by_id = {step["id"]: step for step in scan["steps"]}
    assert set(by_id) == {"discover", "enrich_topics", "assemble"}
    assert by_id["enrich_topics"]["foreach"] == "steps.discover.output.candidates"
    assert by_id["enrich_topics"]["iteration_id"] == "${item.id}"
    assert by_id["enrich_topics"]["overwrite_output"] is False
    assert by_id["discover"]["overwrite_output"] is False
    assert by_id["assemble"]["overwrite_output"] is False
    assert by_id["assemble"]["output"] == (
        "rag-goldens/state/docs/${input.source.slug}/${input.output_file}"
    )
    assert by_id["enrich_topics"]["workspace_access"] == "read"
    assert by_id["assemble"]["workspace_access"] == "none"

    discovery = (ROOT / by_id["discover"]["prompt_file"]).read_text()
    enrichment = (ROOT / by_id["enrich_topics"]["prompt_file"]).read_text()
    assembly = (ROOT / by_id["assemble"]["prompt_file"]).read_text()
    assert "At most 12 distinct major topics" in discovery
    assert "at most 50 lines" in discovery
    assert "Topic candidate:" in enrichment
    assert "Read ONLY source.path" in enrichment
    assert "No tool calls" in assembly
    assert "STATUS IS MONOTONIC" in assembly
    assert "profile_path" in assembly

    # Existing consolidation consumes exactly the same scan file paths.
    consolidation = config(BASE / "flows/consolidate-document.toml")
    source = consolidation["steps"][0]["json_inputs"]["scans"]
    assert source["path"] == (
        "rag-goldens/state/docs/${input.source.slug}/scan-${each.id}.json"
    )
    assert steps["section_topics"]["input"]["output_file"] == (
        "scan-${item.id}.json"
    )
    assert steps["direct_topics"]["input"]["output_file"] == (
        "profiles/direct.json"
    )



def test_reduce_batches_uses_lossless_topic_profile_fragmentation():
    flow = config(BASE / "flows/reduce-document.toml")
    split = flow["steps"][0]
    op = split["json_operation"]
    assert split["id"] == "reduce_batches"
    assert op["kind"] == "batch_arrays"
    assert op["array_paths"] == ["/topics", "/warnings"]
    assert op["target_fragment_bytes"] < op["max_batch_bytes"]
    assert op["target_fragment_bytes"] == 12000
    assert split["json_inputs"]["merges"]["iterate"] == "input.batches[]"
    assert split["json_inputs"]["merges"]["path"].endswith(
        "/merged-${each.id}.json"
    )
    assert split["overwrite_output"] is False
    assert flow["steps"][1]["foreach"] == "steps.reduce_batches.output.batches"



def test_large_document_section_cap_matches_cli_agent():
    analyzer = config(BASE / "flows/analyze-document.toml")
    section_step = next(s for s in analyzer["steps"] if s["id"] == "sections")
    sectioning = section_step["filesystem_operation"]
    assert sectioning["kind"] == "markdown_sections"
    assert sectioning["target_chars"] == 12000
    assert sectioning["max_sections"] == 512
    assert section_step["overwrite_output"] is False
    assert analyzer["steps"][2]["foreach"] == "steps.sections.output.sections"



def test_rag_golden_checkpoint_snapshot_and_json_restarts_are_bounded():
    root = config(BASE / "flow.toml")
    assert root["checkpoint"] == {
        "max_snapshot_bytes": 600_000_000,
        "max_candidates": 100_000,
    }
    scan = config(BASE / "flows/scan-section.toml")
    for step in scan["steps"]:
        assert step["id"] in {"discover", "enrich_topics", "assemble"}
        assert step["response_format"] == "json"
        assert step["json_restart_attempts"] == 1
        assert step["overwrite_output"] is False



def test_cross_document_batching_splits_complete_arrays_at_every_stage():
    """All four semantic batching stages must tolerate oversized JSON records."""
    cases = [
        ("global-topics.toml", "profile_batches", "profiles",
         ["/topics", "/warnings"], 32000, 12000),
        ("batch-candidates.toml", "batch", "candidates",
         ["/groups", "/warnings"], 12000, 5000),
        ("batch-reduce1.toml", "batch", "themes",
         ["/groups", "/warnings"], 12000, 5000),
        ("batch-reduce2.toml", "batch", "summaries",
         ["/groups", "/warnings"], 12000, 5000),
        ("batch-reduce3.toml", "batch", "summaries",
         ["/groups", "/warnings"], 12000, 5000),
    ]
    for file, step_id, input_name, paths, limit, target in cases:
        steps = config(BASE / "flows" / file)["steps"]
        step = next(step for step in steps if step["id"] == step_id)
        assert step["json_operation"] == {
            "kind": "batch_arrays",
            "array_paths": paths,
            "target_fragment_bytes": target,
            "input": input_name,
            "batch_size": 4 if file == "global-topics.toml" else 2,
            "max_batch_bytes": limit,
        }
        assert target < limit
        assert step["overwrite_output"] is False
        input_path = step["json_inputs"][input_name]["path"]
        if file == "global-topics.toml":
            assert input_path == "${each.path}"
        else:
            assert input_path.endswith(".json")


def test_cross_document_batching_retains_existing_downstream_contracts():
    global_steps = config(BASE / "flows/global-topics.toml")["steps"]
    global_by_id = {step["id"]: step for step in global_steps}
    assert global_by_id["candidates"]["foreach"] == (
        "steps.profile_batches.output.batches"
    )
    assert global_by_id["reduce1"]["foreach"] == (
        "steps.batch_candidates.output.batches"
    )
    assert global_by_id["reduce2"]["foreach"] == (
        "steps.batch_reduce1.output.batches"
    )
    assert global_by_id["reduce3"]["foreach"] == "steps.batch_reduce2.output.batches"
    for file in ("batch-candidates.toml", "batch-reduce1.toml",
                 "batch-reduce2.toml", "batch-reduce3.toml"):
        subflow = config(BASE / "flows" / file)
        assert subflow["result"] == "steps.batch.output"
        assert subflow["steps"][0]["json_operation"]["kind"] == "batch_arrays"


def test_scan_assemble_checkpoint_template_is_scoped_to_doc_state():
    """Do not let scan assembly claim unrelated global topics checkpoints."""
    import re

    scan = config(BASE / "flows/scan-section.toml")
    assemble = next(step for step in scan["steps"] if step["id"] == "assemble")
    template = assemble["output"]
    assert template.startswith("rag-goldens/state/docs/")
    # Model the conservative full-template matcher used by cli-agent: every
    # placeholder can match arbitrary characters including separators.
    pattern = re.escape(template)
    for placeholder in ("${input.source.slug}", "${input.output_file}"):
        pattern = pattern.replace(re.escape(placeholder), ".*?")
    regex = re.compile(r"\A" + pattern + r"\Z", re.DOTALL)
    assert regex.fullmatch("rag-goldens/state/docs/test/scan-s027.json")
    assert regex.fullmatch("rag-goldens/state/docs/test/profiles/direct.json")
    assert not regex.fullmatch("rag-goldens/state/topics/profile-batches.json")
    assert not regex.fullmatch("rag-goldens/state/topics/batch-registry.json")



def test_global_reductions_use_smaller_bounded_inputs_without_source_loss():
    # Model prompts receive already packed batches; these limits directly
    # bound the JSON serialized into reduce1/reduce2 and registry prompts.
    for filename in (
        "batch-candidates.toml", "batch-reduce1.toml", "batch-reduce2.toml",
        "batch-reduce3.toml",
    ):
        flow = config(BASE / "flows" / filename)
        step = flow["steps"][0]
        operation = step["json_operation"]
        assert operation["kind"] == "batch_arrays"
        assert operation["array_paths"] == ["/groups", "/warnings"]
        assert operation["max_batch_bytes"] == 12000
        assert operation["batch_size"] == 2
        assert operation["target_fragment_bytes"] == 5000
        assert not step["overwrite_output"]
    global_steps = {step["id"]: step for step in
                    config(BASE / "flows/global-topics.toml")["steps"]}
    assert global_steps["candidates"]["output"].endswith(
        "candidates-${iteration.id}.json"
    )
    assert global_steps["reduce1"]["foreach"] == (
        "steps.batch_candidates.output.batches"
    )
    assert global_steps["reduce2"]["foreach"] == (
        "steps.batch_reduce1.output.batches"
    )


def test_scan_section_compacts_only_internal_checkpoints():
    section = config(BASE / "flows/scan-section.toml")
    assert section["checkpoint"]["retain_intermediate"] is False
    assert section["result"] == "steps.assemble.output"
    steps = {step["id"]: step for step in section["steps"]}
    assert steps["discover"]["output"].endswith("discovery-${input.scan_id}.json")
    assert steps["enrich_topics"]["output"].endswith("evidence-${input.scan_id}-${iteration.id}.json")
    assert steps["assemble"]["output"].endswith("/${input.output_file}")


def test_source_location_questions_rejected_even_if_reviewer_accepts(tmp_path):
    group, draft, review = fixture(tmp_path)
    bad = (
        "In welchem Dokument wird die Tokenvalidierung beschrieben?",
        "Welche Datei beschreibt die Tokenvalidierung?",
        "Wo wird der Umgang mit Tokens dokumentiert?",
        "Which document describes token validation?",
        "Where is token validation documented?",
        "Compare the source documents about token validation.",
    )
    for question in bad:
        assert question_is_about_sources(question), question
        assert make_golden(
            tmp_path, group, {**draft, "question": question}, review, {}
        ) is None
    for question in (
        "Welche Dokumentationspflichten gelten bei der Tokenvalidierung?",
        "Was passiert bei fehlendem Authentifizierungstoken?",
        "Wie müssen Gateway und Policy mit fehlenden Tokens umgehen?",
        "How does the gateway enforce authentication for requests?",
    ):
        assert not question_is_about_sources(question), question


def test_additional_variant_export_preserves_base_question(tmp_path):
    group, draft, review = fixture(tmp_path)
    state = tmp_path / "rag-goldens/state"
    (state / "topics").mkdir(parents=True)
    (state / "plans").mkdir()
    variants = state / "variants" / group["id"]
    variants.mkdir(parents=True)
    (state / "topics/batch-registry.json").write_text(json.dumps({
        "batches": [{"id": "b0001", "items": [
            {"status": "ok", "groups": [], "warnings": []}]}]
    }), encoding="utf-8")
    (state / "topics/registry-b0001.json").write_text(json.dumps({
        "status": "ok", "groups": [group], "warnings": []}), encoding="utf-8")
    (state / ("draft-" + group["id"] + ".json")).write_text(json.dumps(draft))
    (state / ("review-" + group["id"] + ".json")).write_text(json.dumps(review))
    plan = state / "plans" / ("plan-" + group["id"] + ".json")
    plan.write_text(json.dumps({"group_id": group["id"],
        "variants": [{"id": "v0001", "focus": "missing token consequences"}]}))
    new_draft = {**draft, "variant_id": "v0001", "question":
        "How do both gateway and policy handle missing authentication tokens?"}
    new_review = {**review, "variant_id": "v0001"}
    (variants / "draft-v0001.json").write_text(json.dumps(new_draft))
    (variants / "review-v0001.json").write_text(json.dumps(new_review))
    stats = export(tmp_path)
    assert stats["accepted"] == 2
    assert stats["total_question_slots"] == 2
    output = json.loads((tmp_path / "rag-goldens/goldens.json").read_text())
    assert {g["id"] for g in output} == {"b0001-g0001", "b0001-g0001-v0001"}

    # A single v0002 variant is valid: plan IDs name actual checkpoints,
    # and no ordering constraint is needed for export.
    plan.write_text(json.dumps({"group_id": group["id"],
        "variants": [{"id": "v0002", "focus": "valid variant without v0001"}]}))
    stats = export(tmp_path)
    assert stats["accepted"] == 1
    assert stats["missing"] == 1
    assert stats.get("invalid_variant_entries", 0) == 0


def test_variant_flow_contract_and_bounded_global_matching():
    group = config(BASE / "flows/process-group.toml")
    by_id = {step["id"]: step for step in group["steps"]}
    assert by_id["extra_variants"]["foreach"] == "steps.plan_variants.output.variants"
    assert "plan-" in by_id["plan_variants"]["output"]
    child = config(BASE / "flows/process-variant.toml")
    assert child["steps"][0]["output"] != child["steps"][1]["output"]
    assert all("variants/" in step["output"] for step in child["steps"])
    assert child["steps"][1]["vars"]["base_draft"] == "${input.base_draft}"
    assert "{{var:base_draft}}" in (
        BASE / "prompts/10_review_variant.md"
    ).read_text(encoding="utf-8")
    global_steps = {s["id"]: s for s in config(BASE / "flows/global-topics.toml")["steps"]}
    assert global_steps["reduce3"]["foreach"] == "steps.batch_reduce2.output.batches"
    assert global_steps["registry_batches"]["flow"].endswith("/batch-reduce3.toml")



def test_question_dedup_keeps_technical_punctuation():
    assert question_dedup_key("How do C++ clients authenticate?") != (
        question_dedup_key("How do C# clients authenticate?")
    )
    assert question_dedup_key("How does Node.js authenticate?") != (
        question_dedup_key("How does Nodejs authenticate?")
    )
    assert question_dedup_key("How does .NET authenticate?") != (
        question_dedup_key("How does NET authenticate?")
    )
    assert question_dedup_key("  HOW   DO C++ clients authenticate?? ") == (
        question_dedup_key("How do C++ clients authenticate?")
    )


def test_export_preserves_csharp_and_cpp_cases(tmp_path):
    group, draft, review = fixture(tmp_path)
    state = tmp_path / "rag-goldens/state"
    (state / "topics").mkdir(parents=True)
    (state / "plans").mkdir()
    variants = state / "variants" / group["id"]
    variants.mkdir(parents=True)
    (state / "topics/batch-registry.json").write_text(json.dumps({
        "batches": [{"id": "b0001", "items": [
            {"status": "ok", "groups": [], "warnings": []}]}]
    }), encoding="utf-8")
    (state / "topics/registry-b0001.json").write_text(json.dumps({
        "status": "ok", "groups": [group], "warnings": []}), encoding="utf-8")
    baseline = {**draft, "question":
        "How do C++ clients authenticate requests through the gateway and policy?"}
    (state / ("draft-" + group["id"] + ".json")).write_text(json.dumps(baseline))
    (state / ("review-" + group["id"] + ".json")).write_text(json.dumps(review))
    (state / "plans" / ("plan-" + group["id"] + ".json")).write_text(
        json.dumps({"group_id": group["id"], "variants": [
            {"id": "v0001", "focus": "C# authentication handling"}
        ]}))
    alternate = {**draft, "variant_id": "v0001", "question":
        "How do C# clients authenticate requests through the gateway and policy?"}
    alternate_review = {**review, "variant_id": "v0001"}
    (variants / "draft-v0001.json").write_text(json.dumps(alternate))
    (variants / "review-v0001.json").write_text(json.dumps(alternate_review))
    outcome = export(tmp_path)
    assert outcome["accepted"] == 2
    assert outcome.get("duplicates", 0) == 0



def test_batch_manifest_names_are_disjoint_from_dynamic_json_outputs():
    """Regression for ambiguous static/dynamic checkpoint ownership.

    The flow runner snapshots dynamic outputs using full-path regex matching,
    with placeholders treated as unconstrained .*? text (Windows insensitive).
    Batch manifest paths must NOT match those templates.
    """
    manifest_paths = {}
    dynamic_templates = {}
    flows = [BASE / "flow.toml", *sorted((BASE / "flows").glob("*.toml"))]
    for file in flows:
        for step in config(file)["steps"]:
            output = step.get("output")
            if not output:
                continue
            placeholders = re.findall(r"\$\{[^}]+\}", output)
            if placeholders:
                matcher = re.escape(output)
                for placeholder in placeholders:
                    matcher = matcher.replace(re.escape(placeholder), ".*?")
                dynamic_templates[(file.name, step["id"])] = re.compile(
                    r"\A" + matcher + r"\Z", re.IGNORECASE | re.DOTALL
                )
            else:
                manifest_paths.setdefault(output, []).append((file.name, step["id"]))
    expected = {
        "rag-goldens/state/topics/batch-reduce1.json": ("batch-reduce1.toml", "batch"),
        "rag-goldens/state/topics/batch-reduce3.json": ("batch-reduce2.toml", "batch"),
        "rag-goldens/state/topics/batch-registry.json": ("batch-reduce3.toml", "batch"),
    }
    for output, owner in expected.items():
        assert manifest_paths[output] == [owner]
        assert not [step for step, matcher in dynamic_templates.items()
                    if matcher.fullmatch(output)], output

    # Reproduce why the old naming was incompatible with strict resume.
    overlaps = {
        "rag-goldens/state/topics/reduce1-batches.json":
            ("global-topics.toml", "reduce1"),
        "rag-goldens/state/topics/reduce3-batches.json":
            ("global-topics.toml", "reduce3"),
        "rag-goldens/state/topics/registry-batches.json":
            ("process-registry-batch.toml", "registry"),
    }
    for old_path, owner in overlaps.items():
        assert dynamic_templates[owner].fullmatch(old_path)


def test_export_registry_manifest_matches_final_batch_writer():
    """The exporter and final deterministic batch step use the same name."""
    import inspect

    batch = config(BASE / "flows/batch-reduce3.toml")["steps"][0]
    assert batch["output"] == "rag-goldens/state/topics/batch-registry.json"
    assert "state/topics/batch-registry.json" in inspect.getsource(export)
    assert "registry-batches.json" not in inspect.getsource(export)



def test_optional_plan_validation_preserves_reviewed_variants():
    # The LLM may return variants out of order or verbose focus metadata.
    # The filename ID, not array position or focus length, identifies a draft.
    plan = {
        "group_id": "b0001-g0001", "variants": [
            {"id": "v0002", "focus": "topic b" * 60},
            {"id": "v0001", "focus": "topic a"},
        ],
    }
    ids, warnings, invalid = planned_variant_ids(plan, "b0001-g0001")
    assert ids == ["v0002", "v0001"]
    assert invalid == 0
    assert len(warnings) == 1
    assert "exceeds 240" in warnings[0]


def test_optional_plan_invalid_entries_are_reported_and_skipped():
    plan = {"group_id": "b0001-g0001", "variants": [
        {"id": "v0003", "focus": "not a valid variant ID"},
        {"id": "v0001", "focus": "first"},
        {"id": "v0001", "focus": "duplicate"},
        {"id": "v0002", "focus": ""},
        {"id": "v0002", "focus": "second"},
        {"id": "v0002", "focus": "duplicate"},
        "not an object",
    ]}
    ids, warnings, invalid = planned_variant_ids(plan, "b0001-g0001")
    assert ids == ["v0001", "v0002"]
    assert invalid == 5
    assert len(warnings) == 5
    assert all("skipped" in message for message in warnings)
    # Group identity mismatch is not optional metadata: never mix artifacts.
    with pytest.raises(ValueError, match="Invalid variant plan"):
        planned_variant_ids(plan, "b0002-g0001")
    with pytest.raises(ValueError, match="Invalid variant plan"):
        planned_variant_ids({"group_id": "b0001-g0001", "variants": {}},
                            "b0001-g0001")


def test_export_skips_unusable_optional_plan_without_losing_base(tmp_path):
    group, draft, review = fixture(tmp_path)
    state = tmp_path / "rag-goldens/state"
    (state / "topics").mkdir(parents=True)
    (state / "plans").mkdir()
    (state / "topics/batch-registry.json").write_text(json.dumps({
        "batches": [{"id": "b0001", "items": [
            {"status": "ok", "groups": [], "warnings": []}]}]
    }), encoding="utf-8")
    (state / "topics/registry-b0001.json").write_text(json.dumps({
        "status": "ok", "groups": [group], "warnings": []}), encoding="utf-8")
    (state / ("draft-" + group["id"] + ".json")).write_text(json.dumps(draft))
    (state / ("review-" + group["id"] + ".json")).write_text(json.dumps(review))
    (state / "plans" / ("plan-" + group["id"] + ".json")).write_text(
        json.dumps({"group_id": group["id"], "variants": [
            {"id": "v0003", "focus": "invalid ID"},
            {"id": "v0002", "focus": ""},
        ]}))
    summary = export(tmp_path)
    assert summary["accepted"] == 1
    assert summary["invalid_variant_entries"] == 2
    assert len(summary["variant_plan_warnings"]) == 2
    output = json.loads((tmp_path / "rag-goldens/goldens.json").read_text())
    assert [g["id"] for g in output] == [group["id"]]


def test_golden_generator_root_inputs():
    root = config(BASE / "flow.toml")
    assert root["inputs"] == ["doctrine_path"]
    assert root["input_defaults"] == {"doctrine_path": "doctrines"}
    inventory = next(step for step in root["steps"] if step["id"] == "inventory")
    assert inventory["filesystem_operation"]["directory"] == "${input.doctrine_path}"
