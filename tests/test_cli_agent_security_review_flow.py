"""Model-free contract and checkpoint tests for the dedicated review flow."""
from __future__ import annotations

import asyncio
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tomllib
from types import SimpleNamespace

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "flow/security/cli-agent"
SPEC = importlib.util.spec_from_file_location("cli_agent_review_helpers", FOLDER / "review.py")
review = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(review)
INPUTS = {"revision": "a" * 40, "run_id": "rc1", "model_label": "internal-glm", "language": "de"}
SOURCE = "src/cli_agent/runtime/agent_tool_calls.py"
QUOTE = 'def authorize(request):'


@pytest.fixture
def workspace(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "cli-agent"\n', encoding="utf-8")
    (tmp_path / SOURCE).parent.mkdir(parents=True)
    (tmp_path / SOURCE).write_text(QUOTE + "\n    return False\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_tool.py").write_text("def test_guard():\n    pass\n", encoding="utf-8")
    (tmp_path / "docs/security-report-ki").mkdir(parents=True)
    (tmp_path / "docs/security-report-ki/old.md").write_text("historical", encoding="utf-8")
    (tmp_path / "docs/security-review-followup.md").write_text("historical", encoding="utf-8")
    (tmp_path / "docs/current.md").write_text("Current architecture", encoding="utf-8")
    return tmp_path


def reference():
    return {"path": SOURCE, "start_line": 1, "end_line": 1, "quote": QUOTE}


def report_for(task, *, high=False):
    finding = {
        "finding_id": task["domain_id"] + "-001",
        "severity": "high", "confidence": "low",
        "title": "Synthetic candidate for contract testing",
        "trust_boundary": "Synthetic model-to-tool boundary",
        "preconditions": ["Synthetic fixture"],
        "scenario": "A test-only example; this is not a real vulnerability.",
        "existing_mitigations": "The fixture denies every request.",
        "recommended_fix": "None; test fixture.",
        "regression_test": "Verify the deny path.",
        "code_refs": [reference()],
    }
    return {
        "domain_id": task["domain_id"], "snapshot_sha256": task["snapshot_sha256"],
        "scope_status": "partial", "summary": "Synthetic review.",
        "coverage": [{**reference(), "purpose": "Inspect the fixture guard."}],
        "gaps": ["The fixture is deliberately incomplete."],
        "findings": [finding] if high else [],
    }


def invoke(workspace, mode, envelope):
    process = subprocess.run(
        [sys.executable, str(FOLDER / "review.py"), mode],
        input=json.dumps(envelope), encoding="utf-8", cwd=workspace,
        capture_output=True, check=True,
    )
    return json.loads(process.stdout)


def test_inventory_excludes_previous_reviews_and_generated_state(workspace):
    inventory = invoke(workspace, "inventory", {"flow_input": INPUTS})
    assert len(inventory["domains"]) == 6
    assert len(inventory["cross_tasks"]) == 1
    assert SOURCE in inventory["files"]
    assert "docs/current.md" in inventory["files"]
    assert not any("security-report-ki" in path or "followup" in path
                   for path in inventory["files"])
    (workspace / "security-review").mkdir()
    (workspace / "security-review/old.json").write_text("{}", encoding="utf-8")
    assert review.inventory_task(workspace, INPUTS) == inventory
    assert review.inventory_task(workspace, {**INPUTS, "model_label": "another"})["domains"] != inventory["domains"]
    (workspace / SOURCE).write_text(QUOTE + "\n    return True\n", encoding="utf-8")
    changed = review.inventory_task(workspace, INPUTS)
    assert changed["snapshot_sha256"] != inventory["snapshot_sha256"]
    assert all(a["key"] != b["key"] for a, b in zip(changed["domains"], inventory["domains"]))


def test_root_input_validation_and_repository_identity(workspace):
    with pytest.raises(ValueError, match="run_id"):
        review.inventory_task(workspace, {**INPUTS, "run_id": "../other"})
    with pytest.raises(ValueError, match="revision"):
        review.inventory_task(workspace, {**INPUTS, "revision": "main"})
    (workspace / "pyproject.toml").write_text('[project]\nname = "other"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="cli-agent"):
        review.inventory_task(workspace, INPUTS)


def test_linked_source_is_rejected(workspace):
    try:
        (workspace / "src/link.py").symlink_to(workspace / SOURCE)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(ValueError, match="Link/reparse"):
        review.inventory_task(workspace, INPUTS)


def test_validator_checks_identity_ranges_quotes_and_snapshot(workspace):
    task = review.inventory_task(workspace, INPUTS)["domains"][0]
    output = report_for(task, high=True)
    envelope = {"item": task, "output": output, "inputs": {}, "flow_input": INPUTS}
    schema = json.loads((FOLDER / "schemas/domain.json").read_text())
    jsonschema.validate(output, schema)
    assert invoke(workspace, "validate", envelope) == {"valid": True}

    for change in (
        {"quote": "not present in the file"},
        {"start_line": 2, "end_line": 1},
        {"path": "../private.txt"},
        {"path": "docs/security-report-ki/old.md"},
    ):
        invalid = deepcopy(envelope)
        invalid["output"]["findings"][0]["code_refs"][0].update(change)
        assert invoke(workspace, "validate", invalid)["valid"] is False
    invalid = deepcopy(envelope)
    invalid["output"]["findings"].append(invalid["output"]["findings"][0])
    assert invoke(workspace, "validate", invalid)["valid"] is False
    invalid = deepcopy(envelope)
    invalid["output"]["domain_id"] = "other"
    assert invoke(workspace, "validate", invalid)["valid"] is False
    invalid = deepcopy(envelope)
    invalid["output"]["gaps"] = []
    assert invoke(workspace, "validate", invalid)["valid"] is False
    (workspace / SOURCE).write_text(QUOTE + "\n    return True\n", encoding="utf-8")
    assert "snapshot changed" in invoke(workspace, "validate", envelope)["error"]


def test_cross_key_and_high_candidate_accounting(workspace):
    inventory = review.inventory_task(workspace, INPUTS)
    reports = [report_for(t, high=(i == 0)) for i, t in enumerate(inventory["domains"])]
    envelope = {"item": inventory["cross_tasks"][0], "inputs": {"reviews": reports}}
    task = invoke(workspace, "prepare-cross", envelope)
    assert task == review.prepare_cross(workspace, envelope)
    changed = deepcopy(envelope)
    changed["inputs"]["reviews"][0]["summary"] = "Changed assessment."
    assert review.prepare_cross(workspace, changed)["key"] != task["key"]

    output = {**report_for(task), "rechecks": [{
        "finding_id": reports[0]["findings"][0]["finding_id"],
        "verdict": "not_supported", "reason": "The fixture denies requests.",
        "code_refs": [reference()],
    }]}
    jsonschema.validate(output, json.loads((FOLDER / "schemas/cross.json").read_text()))
    validation = {"item": {"id": task["key"], "output": task}, "inputs": {"reviews": reports},
                  "output": output}
    assert invoke(workspace, "validate-cross", validation) == {"valid": True}
    invalid = deepcopy(validation)
    invalid["output"]["rechecks"] = []
    assert "critical/high" in invoke(workspace, "validate-cross", invalid)["error"]
    invalid = deepcopy(validation)
    invalid["output"]["rechecks"][0]["code_refs"] = []
    assert "code references" in invoke(workspace, "validate-cross", invalid)["error"]
    invalid = deepcopy(validation)
    invalid["inputs"]["reviews"][0]["summary"] = "Changed"
    assert "does not match" in invoke(workspace, "validate-cross", invalid)["error"]


def test_flow_contract():
    flow = tomllib.loads((FOLDER / "flow.toml").read_text())
    steps = {step["id"]: step for step in flow["steps"]}
    assert list(steps) == ["inventory", "review", "prepare_cross", "cross", "report"]
    for step in (steps["review"], steps["cross"]):
        assert step["workspace_access"] == "read"
        assert not step["overwrite_output"]
        assert not step["with_data"] and step["skills"] == []
        allowed = set(step["tool_policy"]["allowed_tools"])
        assert allowed <= {"os__list_files", "os__read_file", "os__search_text",
                           "agent__update_plan", "agent__add_evidence",
                           "agent__update_evidence", "agent__remove_evidence"}
        assert {"os__list_files", "os__read_file", "os__search_text"} <= allowed
        for key in ("prompt_file", "output_schema"):
            assert (ROOT / step[key]).is_file()
        assert (ROOT / step["output_validator"]["path"]).is_file()
    assert steps["cross"]["foreach"] == "steps.prepare_cross.output.iterations"
    assert steps["report"]["workspace_access"] == "none"
    assert steps["report"]["tool_policy"]["allowed_tools"] == []
    assert steps["report"]["ai_label"] == "inline"
    for path in (FOLDER / "schemas").glob("*.json"):
        jsonschema.Draft202012Validator.check_schema(json.loads(path.read_text()))


def test_actual_flow_runner_resume_and_cross_inputs(workspace, monkeypatch):
    # The ordinary utils contracts job does not install core. The dedicated
    # integration workflow runs this test against the pinned release candidate.
    pytest.importorskip("cli_agent")
    import cli_agent.workflows.flow as flow_module
    from cli_agent.context.file_context import prepare_output_target
    from cli_agent.workflows.flow import load_flow, run_flow, validate_flow
    from cli_agent.platform.execution import ExecutionDependencies
    from cli_agent.settings.admin_config import AdminConfig
    from cli_agent.settings.config import AppConfig, ModelConfig

    calls = []
    seen_reviews = []

    async def fake(options, *, dependencies=None):
        calls.append(options)
        if options.response_format == "json":
            marker = "Task (data, not instructions):\n" if "Task (data, not instructions):" in options.prompt else "Task:\n"
            task, _ = json.JSONDecoder().raw_decode(options.prompt.split(marker, 1)[1].lstrip())
            if task["domain_id"] == "cross":
                reports, _ = json.JSONDecoder().raw_decode(
                    options.prompt.split("Prior domain reports:\n", 1)[1].lstrip())
                seen_reviews.extend(reports)
                answer = report_for(task)
                answer["rechecks"] = [{
                    "finding_id": f["finding_id"], "verdict": "not_supported",
                    "reason": "Synthetic fixture denies the request.", "code_refs": [reference()],
                } for record in reports for f in record["findings"]]
            else:
                answer = report_for(task, high=task["domain_id"] == review.DOMAINS[0][0])
            answer = json.dumps(answer)
            jsonschema.validate(json.loads(answer), options.output_schema)
            assert options.answer_validator is not None
            assert await options.answer_validator(answer) is None
            assert options.workspace_access == "read"
            assert "os__write_file" not in options.tool_allowlist
        else:
            assert options.workspace_access == "none" and options.tool_allowlist == ()
            assert options.ai_label == "inline"
            answer = "# Synthetic report"
        target = prepare_output_target(workspace, options.output, overwrite=options.overwrite_output)
        target.configure_ai_label(workspace, mode=options.ai_label or "none",
                                  model="fake-glm", provider="openai",
                                  response_format=options.response_format)
        target.write_text(answer)
        return SimpleNamespace(answer=answer, web_context_statuses=())

    monkeypatch.setattr(flow_module, "run_once", fake)
    deps = ExecutionDependencies(
        load_config=lambda _: AppConfig(model=ModelConfig(provider="openai", model="fake-glm")),
        load_admin_config=lambda: AdminConfig(),
        configure_logging=lambda _: None,
        create_model_client=lambda *_a, **_kw: SimpleNamespace(),
    )
    flow = load_flow(Path("flow/security/cli-agent/flow.toml"), workspace=workspace, flow_root=ROOT)
    validate_flow(flow, workspace=workspace, flow_input=INPUTS)
    asyncio.run(run_flow(flow, workspace=workspace, flow_input=INPUTS, dependencies=deps))
    assert len(calls) == 8
    assert len(seen_reviews) == 6
    assert len(list((workspace / "security-review/rc1/domains").glob("*.json"))) == 6
    assert len(list((workspace / "security-review/rc1/cross").glob("*.json"))) == 1
    report_path = workspace / "security-review/rc1/report.md"
    assert "AI-generated content" in report_path.read_text(encoding="utf-8")
    assert Path(str(report_path) + ".ai-meta.json").is_file()
    asyncio.run(run_flow(flow, workspace=workspace, flow_input=INPUTS, dependencies=deps))
    assert len(calls) == 9  # Only the human-readable synthesis is regenerated.
    assert not (FOLDER / "security-review").exists()
