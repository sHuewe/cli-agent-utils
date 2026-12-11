"""Contract tests for interchangeable AgentWrapper-based Golden evaluation."""
from __future__ import annotations

import ast
import asyncio
import json
import sys
import types
from functools import partial
from types import SimpleNamespace
from pathlib import Path

import pytest

from flow.rag.generate_goldens import utils as benchmark

BASE = Path(__file__).resolve().parents[1] / "flow/rag/generate_goldens"


def notebook_code():
    notebook = json.loads((BASE / "benchmark.ipynb").read_text(encoding="utf-8"))
    return [
        "".join(cell["source"])
        for cell in notebook["cells"]
        if cell["cell_type"] == "code"
    ]


def notebook_text():
    return "\n".join(notebook_code())


def wrapper_namespace():
    """Expose the actual imported helpers with explicit test configuration."""
    env = {"NOTEBOOK_DIR": BASE}
    env["create_wrapper"] = lambda spec: benchmark.create_wrapper(
        spec, notebook_dir=env["NOTEBOOK_DIR"],
    )
    env["invoke_agent"] = partial(benchmark.invoke_agent, timeout_seconds=600)
    env["normalize_answer"] = benchmark.normalize_answer
    return env


def implementation_text():
    return (BASE / "utils.py").read_text(encoding="utf-8")


def test_notebook_syntax_and_unmodified_golden_reference():
    code = notebook_text()
    implementation = implementation_text()
    for cell in notebook_code():
        compile(cell, "<notebook>", "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
    compile(implementation, "<utils>", "exec")
    assert "create_dataset(GOLDENS_FILE, MAX_CASES" in code
    assert "await ask_agents(" in code
    assert "await evaluate_agents(" in code
    assert "summarize_goldens(" in code
    assert "summarize_agents(" in code
    assert 'dataset.add_goldens_from_json_file(str(goldens_file))' in implementation
    assert '"expected_output": golden.expected_output' in implementation
    assert "await invoke_agent(wrapper, golden.input," in implementation
    assert "dataset.evals_iterator(" not in code + implementation
    assert "DeepEvalTarget" not in code + implementation
    assert "from scripts" not in code + implementation
    assert "metric.a_measure(case)" in implementation


def test_exported_native_deepeval_goldens():
    export = (BASE / "scripts/export.py").read_text(encoding="utf-8")
    assert '"deepeval-goldens.json"' in export
    assert '"golden_id": g["id"]' in export
    assert '"input": g["input"]' in export
    assert '"expected_output": g["expected_output"]' in export
    assert '"context": [item["quote"]' not in export
    assert '"retrieval_context": [item["quote"]' not in export


def test_wrapper_protocol_and_factory_has_no_deepeval_dependency():
    import inspect

    code = implementation_text()
    factory = inspect.getsource(benchmark.create_wrapper)
    assert "class AgentWrapper(Protocol):" in code
    assert "async def start(self) -> None:" in code
    assert "async def answer(self, question: str)" in code
    assert "async def close(self) -> None:" in code
    assert "inspect.isclass(wrapper_class)" in factory
    assert 'wrapper = wrapper_class(**spec.get("kwargs", {}))' in factory
    assert "from cli_agent" not in code + notebook_text()
    assert "CliAgentWrapper" not in factory
    assert 'if entrypoint == "builtin:cli-agent":' not in factory
    assert "wrapper_class = getattr(module, class_name)" in factory
    assert "importlib.util.spec_from_file_location(sibling_name, sibling)" in factory
    assert "deepeval" not in factory
    assert "target.ask(" not in code


def test_team_wrapper_lifecycle_and_question_only(monkeypatch):
    env = wrapper_namespace()
    calls = []
    package = types.ModuleType("team_b")
    package.__path__ = []
    module = types.ModuleType("team_b.adapter")

    class TeamWrapper:
        def __init__(self, *, model):
            self.model = model

        async def start(self):
            calls.append(("start", self.model))

        async def answer(self, question):
            calls.append(("answer", question))
            return {"answer": question.upper(), "retrieval_context": ["selected passage"]}

        async def close(self):
            calls.append(("close", self.model))

    module.TeamWrapper = TeamWrapper
    monkeypatch.setitem(sys.modules, "team_b", package)
    monkeypatch.setitem(sys.modules, "team_b.adapter", module)

    instance = env["create_wrapper"]({
        "entrypoint": "team_b.adapter:TeamWrapper",
        "kwargs": {"model": "model-x"},
    })

    async def run():
        await instance.start()
        answer = await env["invoke_agent"](instance, "Q1")
        await instance.close()
        return answer

    answer = asyncio.run(run())
    assert calls == [("start", "model-x"), ("answer", "Q1"), ("close", "model-x")]
    assert answer == {
        "actual_output": "Q1", "retrieval_context": ["selected passage"],
        "tools_called": None,
    }


def test_built_in_retrieval_validation():
    from flow.rag.generate_goldens.cli_agent_wrapper import selected_knowledge_passages
    trace = {
        "content_included": True, "truncated": False,
        "selected": [{"content": "Observed passage"}],
    }
    assert selected_knowledge_passages(trace) == ["Observed passage"]
    assert selected_knowledge_passages({**trace, "truncated": True}) is None
    assert selected_knowledge_passages({**trace, "selected": [{"content": ""}]}) is None


def test_wrapper_validation_and_missing_methods(monkeypatch):
    env = wrapper_namespace()
    with pytest.raises(ValueError, match="entrypoint"):
        env["create_wrapper"]({"entrypoint": "bad-entrypoint"})
    with pytest.raises(ValueError, match="Invalid wrapper module"):
        env["create_wrapper"]({"entrypoint": "../file:Wrapper"})
    with pytest.raises(ValueError, match="Invalid wrapper class"):
        env["create_wrapper"]({"entrypoint": "valid.module:wrong-name"})
    with pytest.raises(ValueError, match="empty answer"):
        env["normalize_answer"](" ")
    with pytest.raises(TypeError, match="string or an answer mapping"):
        env["normalize_answer"](7)
    with pytest.raises(ValueError, match="retrieval_context"):
        env["normalize_answer"]({"answer": "ok", "retrieval_context": [""]})
    assert env["normalize_answer"]({"answer": "ok", "retrieval_context": []}) == {
        "actual_output": "ok",
        "retrieval_context": None,
        "tools_called": None,
    }
    assert env["normalize_answer"]({"answer": "ok", "retrieval_context": None}) == {
        "actual_output": "ok",
        "retrieval_context": None,
        "tools_called": None,
    }

    module = types.ModuleType("fake_wrapper")
    class MissingClose:
        async def start(self): pass
        async def answer(self, question): return "ok"
    module.MissingClose = MissingClose
    monkeypatch.setitem(sys.modules, "fake_wrapper", module)
    with pytest.raises(TypeError, match="missing close"):
        env["create_wrapper"]({"entrypoint": "fake_wrapper:MissingClose"})


def test_execution_loop_starts_once_closes_and_restarts_on_error(tmp_path, monkeypatch):
    calls = []
    failed_once = False

    class Wrapper:
        async def start(self):
            calls.append("start")

        async def answer(self, question):
            nonlocal failed_once
            calls.append(question)
            if question == "q2" and not failed_once:
                failed_once = True
                raise TimeoutError()
            return "answer " + question

        async def close(self):
            calls.append("close")

    monkeypatch.setattr(benchmark, "create_wrapper", lambda *a, **k: Wrapper())
    dataset = fake_dataset("q1", "q2", "q3")
    agents = {"team": {"entrypoint": "team:Wrapper", "revision": "1"}}
    options = dict(goldens_file=tmp_path / "goldens.json", output_dir=tmp_path,
                   num_runs=2, reuse_legacy_responses=False)
    responses, failures = asyncio.run(benchmark.ask_agents(dataset, agents, **options))
    assert len(responses["team"]) == 5
    assert failures["team"][("q2", 1)] == {
        "status": "error", "attempts": 1, "error": "TimeoutError",
    }
    assert calls == ["start", "q1", "q2", "close", "start", "q3", "close",
                     "start", "q1", "q2", "q3", "close"]
    calls.clear()
    recovered, failures = asyncio.run(benchmark.ask_agents(dataset, agents, **options))
    assert calls == ["start", "q2", "close"]
    assert not failures["team"]
    assert recovered["team"][("q2", 1)]["attempts"] == 2
    for key, record in responses["team"].items():
        assert recovered["team"][key] == record
    calls.clear()
    expanded, failures = asyncio.run(benchmark.ask_agents(
        dataset, agents, **{**options, "num_runs": 3},
    ))
    assert calls == ["start", "q1", "q2", "q3", "close"]
    assert len(expanded["team"]) == 9
    assert not failures["team"]


def fake_dataset(*questions):
    return SimpleNamespace(goldens=[
        SimpleNamespace(input=q, expected_output="reference " + q,
                        additional_metadata={"golden_id": q}, expected_tools=None)
        for q in questions
    ])


def test_caching_keys_and_private_checkpoint(tmp_path):
    import os
    import stat

    code = implementation_text()
    assert '"kwargs": spec.get("kwargs", {})' in code
    assert 'spec["revision"]' in code
    assert '"epoch": cache_epoch' in code
    assert '"entrypoint": spec["entrypoint"]' in code
    assert 'golden.additional_metadata["golden_id"]' in code
    assert 'os.chmod(temporary, 0o600)' in code
    assert 'os.replace(temporary, path)' in code
    path = tmp_path / "checkpoint.json"
    benchmark.save_response(path, {"status": "success"})
    assert benchmark._read_record(path) == {"status": "success"}
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_evaluation_uses_actual_retrieval_context_and_counts_failures():
    code = implementation_text()
    assert 'retrieval_context=response["retrieval_context"]' in code
    assert '"answered": int(answered)' in code
    assert '"agent_failures": int(failure is not None)' in code
    assert 'name="Answer correctness"' in code
    assert 'name="Uncertainty calibration"' in code


def test_deepeval_native_json_loader_if_available(tmp_path):
    deepeval = pytest.importorskip("deepeval.dataset")
    file = tmp_path / "deepeval-goldens.json"
    file.write_text(json.dumps([{
        "input": "Question", "expected_output": "Reference",
        "additional_metadata": {"golden_id": "g1", "required_sources": []},
    }]), encoding="utf-8")
    dataset = deepeval.EvaluationDataset()
    dataset.add_goldens_from_json_file(str(file))
    assert dataset.goldens[0].additional_metadata["golden_id"] == "g1"



def test_optional_tool_calls_normalization_and_redacted_sdk_mapping():
    env = wrapper_namespace()
    normalized = env["normalize_answer"]({
        "answer": "The gateway rejects the request.",
        "retrieval_context": [],
        "tools_called": [
            {
                "name": "search",
                "input_parameters": {"query": "auth"},
                "call_id": "run123",
                "status": "finished",
                "duration_ms": 12.5,
            },
            {"name": "fetch"},
        ],
    })
    assert normalized == {
        "actual_output": "The gateway rejects the request.",
        "retrieval_context": None,
        "tools_called": [
            {"name": "search", "input_parameters": {"query": "auth"},
             "call_id": "run123", "status": "finished", "duration_ms": 12.5},
            {"name": "fetch"},
        ],
    }
    assert env["normalize_answer"]({"answer": "fine", "tools_called": []}) == {
        "actual_output": "fine", "retrieval_context": None, "tools_called": [],
    }
    for bad in (
        {"tools_called": ["search"]},
        {"tools_called": [{"name": ""}]},
        {"tools_called": [{"name": "search", "input_parameters": "secret"}]},
        {"tools_called": [{"name": "search", "duration_ms": -2}]},
        {"tools_called": [{"name": "search", "duration_ms": float("nan")}]},
        {"tools_called": [{"name": "search", "input_parameters": {"x": object()}}]},
        {"tools_called": [{"name": "search", "arguments_truncated": "yes"}]},
    ):
        with pytest.raises(ValueError, match="tools_called|input_parameters"):
            env["normalize_answer"]({"answer": "fine", **bad})
    full = notebook_text()
    from flow.rag.generate_goldens import cli_agent_wrapper
    wrapper_source = Path(cli_agent_wrapper.__file__).read_text(encoding="utf-8")
    assert '"tools_called": [' in wrapper_source
    assert 'for call in result.tool_calls' in wrapper_source
    assert 'call.call_id' in wrapper_source and 'call.duration_ms' in wrapper_source
    assert 'call.status' in wrapper_source
    assert 'if call.input_parameters is not None else {}' in wrapper_source
    assert '"arguments_truncated": call.arguments_truncated' in wrapper_source


def test_tool_correctness_runs_only_for_goldens_with_expected_tools():
    full = implementation_text()
    assert "ToolCorrectnessMetric(" in full
    assert "ToolCall(" in full
    assert "golden.expected_tools is not None" in full
    assert 'response["tools_called"] is not None' in full
    assert 'yield "Tool Correctness", tools,' in full
    assert '"tool_telemetry_cases"' in full
    assert '"total_tool_calls"' in full
    assert '"tool_error_calls"' in full
    assert '"tool_calls_with_arguments"' in full


def test_cli_agent_wrapper_importable_through_same_generic_factory():
    """No special entrypoint, no SDK dependency during import."""
    env = wrapper_namespace()
    spec = {
        "entrypoint": "cli_agent_wrapper:CliAgentWrapper",
        "kwargs": {
            "system_prompt": "Be accurate",
            "include_tool_arguments": False,
        },
    }
    wrapper = env["create_wrapper"](spec)
    assert type(wrapper).__name__ == "CliAgentWrapper"
    assert wrapper.system_prompt == "Be accurate"
    assert wrapper.workspace == Path.cwd().resolve()
    assert wrapper.include_tool_arguments is False
    assert wrapper.agent is None
    for name in ("start", "answer", "close"):
        assert callable(getattr(wrapper, name))


def test_cli_agent_wrapper_lifecycle_and_trace_passthrough(monkeypatch, tmp_path):
    """Exercise real wrapper with SDK stub: one initialization, two resets."""
    import importlib
    from types import SimpleNamespace

    calls = []

    class FakeAgent:
        async def start(self):
            calls.append("start")

        async def reset(self):
            calls.append("reset")

        async def ask(self, question):
            calls.append(("ask", question))
            return SimpleNamespace(
                answer="reply to " + question,
                knowledge_trace={
                    "content_included": True, "truncated": False,
                    "selected": [{"content": "retrieved text"}],
                },
                tool_calls=[
                    SimpleNamespace(
                        name="knowledge__search", call_id=question,
                        status="success", duration_ms=25.0,
                        input_parameters={"query": question},
                        arguments_truncated=False,
                    )
                ],
            )

        async def close(self):
            calls.append("close")

    class FakeBuilder:
        def with_admin_config(self, **kwargs):
            calls.append(("admin_config", kwargs))
            return self

        def with_project_config(self, **kwargs):
            calls.append(("project_config", kwargs))
            return self

        def with_approval_callback(self, callback):
            calls.append(("approval_callback", callback))
            return self

        def with_system_prompt(self, prompt):
            calls.append(("system_prompt", prompt))
            return self

        def with_knowledge_trace(self, **kwargs):
            calls.append(("knowledge_trace", kwargs))
            return self

        def with_tool_trace(self, **kwargs):
            calls.append(("tool_trace", kwargs))
            return self

        def build(self):
            calls.append("build")
            return FakeAgent()

    # The module itself contains no CLI imports at module import time.
    sdk_module = types.ModuleType("cli_agent.sdk")
    sdk_module.AgentBuilder = FakeBuilder
    config_module = types.ModuleType("cli_agent.settings.config")
    from dataclasses import dataclass

    @dataclass
    class OkfConfig:
        repository: str
        required: bool = True

    @dataclass
    class VectorKnowledgeConfig:
        mode: str = "okf"
        database: str = "knowledge.sqlite"
        provider: str = "ollama"
        model: str = "embeddinggemma"
        base_url: str = "http://localhost:11434"
        required: bool = True

    config_module.OkfConfig = OkfConfig
    config_module.VectorKnowledgeConfig = VectorKnowledgeConfig
    config_module.ensure_default_config_file = lambda: tmp_path / "config.toml"
    monkeypatch.setitem(sys.modules, "cli_agent.sdk", sdk_module)
    monkeypatch.setitem(sys.modules, "cli_agent.settings.config", config_module)

    module = importlib.import_module("flow.rag.generate_goldens.cli_agent_wrapper")
    wrapper = module.CliAgentWrapper(
        okf={"repository": str(tmp_path / "knowledge"), "required": False},
        rag={"mode": "okf", "database": "knowledge.sqlite",
             "provider": "ollama", "model": "embeddinggemma",
             "base_url": "http://localhost:11434", "required": False},
        workspace=str(tmp_path), include_tool_arguments=True,
        redact_keys=["private_info"], approve_tools=["knowledge__search"],
        system_prompt="Be accurate",
    )

    async def scenario():
        await wrapper.start()
        first = await wrapper.answer("q1")
        second = await wrapper.answer("q2")
        await wrapper.close()
        await wrapper.close()
        return first, second

    first, second = asyncio.run(scenario())
    assert first["answer"] == "reply to q1"
    assert first["retrieval_context"] == ["retrieved text"]
    assert first["tools_called"] == [{
        "name": "knowledge__search", "call_id": "q1",
        "status": "success", "duration_ms": 25.0,
        "input_parameters": {"query": "q1"}, "arguments_truncated": False,
    }]
    assert second["tools_called"][0]["call_id"] == "q2"
    assert calls.count("start") == 1 and calls.count("close") == 1
    admin = next(v[1] for v in calls if isinstance(v, tuple)
                 and v[0] == "admin_config")
    assert admin["model_allowed_hosts"] == ["REPLACE_WITH_MODEL_HOST.example"]
    assert admin["mcp_allowed_hosts"] == ["REPLACE_WITH_MCP_HOST.example"]
    assert admin["web_allowed_hosts"] == []
    assert "path" not in admin
    project = next(v[1] for v in calls if isinstance(v, tuple)
                   and v[0] == "project_config")
    assert isinstance(project["okf"], OkfConfig)
    assert project["okf"].repository == str(tmp_path / "knowledge")
    assert isinstance(project["knowledge_vector"], VectorKnowledgeConfig)
    assert project["knowledge_vector"].database == "knowledge.sqlite"
    assert calls.count("reset") == 2
    assert [v for v in calls if isinstance(v, tuple) and v[0] == "system_prompt"] == [
        ("system_prompt", "Be accurate")
    ]
    assert [v for v in calls if isinstance(v, tuple) and v[0] == "tool_trace"] == [
        ("tool_trace", {
            "include_arguments": True, "redact_keys": ("private_info",),
        })
    ]


def test_generic_agent_config_cache_files_validation(tmp_path):
    """A config file influences the cache key for any agent module."""
    config = tmp_path / "agent.toml"
    config.write_text("model = 'A'", encoding="utf-8")
    spec = {
        "entrypoint": "any_team.wrapper:Wrapper", "revision": "1",
        "cache_files": [str(config)],
    }
    fingerprint = partial(benchmark.agent_fingerprint,
                          goldens_file=tmp_path / "deepeval-goldens.json")
    first = fingerprint("team-1", spec)
    config.write_text("model = 'B'", encoding="utf-8")
    second = fingerprint("team-1", spec)
    assert first != second
    assert second != fingerprint("team-2", spec)


def test_notebook_paths_and_default_cli_workspace_from_both_start_directories(monkeypatch):
    """Repository cwd and notebook cwd resolve same Goldens, without SDK root."""
    repo = BASE.parents[2]
    config_cell = notebook_code()[0]
    namespaces = []
    for cwd in (repo, BASE):
        monkeypatch.chdir(cwd)
        ns = {}
        exec(compile(config_cell, "<notebook-config>", "exec"), ns)
        assert ns["NOTEBOOK_DIR"] == BASE
        assert ns["GOLDENS_FILE"] == repo / "rag-goldens/deepeval-goldens.json"
        assert ns["OUTPUT_DIR"] == repo / "rag-goldens/evaluation"
        assert ns["AGENTS"]["cli-agent"]["kwargs"]["workspace"] == "."
        namespaces.append(ns)
    assert namespaces[0]["GOLDENS_FILE"] == namespaces[1]["GOLDENS_FILE"]


def test_cli_agent_wrapper_supports_custom_workspace(tmp_path, monkeypatch):
    from flow.rag.generate_goldens.cli_agent_wrapper import CliAgentWrapper

    monkeypatch.chdir(tmp_path)
    assert CliAgentWrapper().workspace == tmp_path
    configured = tmp_path / "agent-files"
    configured.mkdir()
    assert CliAgentWrapper(workspace=str(configured)).workspace == configured



def test_sibling_wrapper_dataclass_import_and_failed_import_cleanup(tmp_path, monkeypatch):
    """Decorators using sys.modules see the module during exec_module()."""
    import hashlib

    env = wrapper_namespace()
    monkeypatch.setitem(env, "NOTEBOOK_DIR", tmp_path)
    path = tmp_path / "dataclass_wrapper.py"
    path.write_text(
        "from __future__ import annotations\n"
        "from dataclasses import dataclass\n"
        "@dataclass\n"
        "class DataclassWrapper:\n"
        "    endpoint: str = 'local'\n"
        "    async def start(self): pass\n"
        "    async def answer(self, question: str): return question\n"
        "    async def close(self): pass\n",
        encoding="utf-8",
    )
    entrypoint = {"entrypoint": "dataclass_wrapper:DataclassWrapper"}
    wrapper = env["create_wrapper"](entrypoint)
    assert wrapper.endpoint == "local"
    assert env["create_wrapper"](entrypoint).__class__ is type(wrapper)

    sibling_name = (
        "_benchmark_sibling_dataclass_wrapper_"
        + hashlib.sha256(str(path.resolve()).encode("utf-8")).hexdigest()[:16]
    )
    assert sibling_name in sys.modules
    monkeypatch.delitem(sys.modules, sibling_name)

    bad_path = tmp_path / "broken_wrapper.py"
    bad_path.write_text("raise RuntimeError('failed to import')\n", encoding="utf-8")
    bad_name = (
        "_benchmark_sibling_broken_wrapper_"
        + hashlib.sha256(str(bad_path.resolve()).encode("utf-8")).hexdigest()[:16]
    )
    with pytest.raises(RuntimeError, match="failed to import"):
        env["create_wrapper"]({"entrypoint": "broken_wrapper:Wrapper"})
    assert bad_name not in sys.modules


def test_cache_identity_separates_relative_kernel_workspaces(tmp_path, monkeypatch):
    """Identical Golden/agent settings must not reuse a different cwd's cache."""
    settings = {
        "entrypoint": "cli_agent_wrapper:CliAgentWrapper",
        "kwargs": {"workspace": "."},
        "revision": "same",
    }
    fingerprint = partial(benchmark.agent_fingerprint,
                          goldens_file=tmp_path / "goldens.json")
    root = tmp_path / "root"
    nested = root / "flow" / "rag" / "generate_goldens"
    nested.mkdir(parents=True)
    monkeypatch.chdir(root)
    first = fingerprint("cli-agent", settings)
    monkeypatch.chdir(nested)
    second = fingerprint("cli-agent", settings)
    assert first != second


def test_cli_agent_knowledge_placeholder_defaults_and_disabled_settings():
    from flow.rag.generate_goldens.cli_agent_wrapper import (
        CliAgentWrapper, EXAMPLE_OKF, EXAMPLE_RAG, _knowledge_config,
    )
    from dataclasses import dataclass

    @dataclass
    class FakeOkf:
        repository: str
        required: bool = True

    @dataclass
    class FakeRag:
        database: str
        mode: str = "okf"
        provider: str = "ollama"
        model: str = "embeddinggemma"
        base_url: str = "http://localhost:11434"
        search_limit: int = 5
        required: bool = True

    defaults = CliAgentWrapper()
    assert defaults.okf == EXAMPLE_OKF
    assert defaults.rag == EXAMPLE_RAG
    assert defaults.okf is not EXAMPLE_OKF
    assert defaults.rag is not EXAMPLE_RAG
    with pytest.raises(ValueError, match="placeholders"):
        _knowledge_config(defaults.okf, FakeOkf, "okf")
    with pytest.raises(ValueError, match="placeholders"):
        _knowledge_config(defaults.rag, FakeRag, "rag")
    with pytest.raises(ValueError, match="Unknown okf"):
        _knowledge_config({"repository": "repo", "other": 1}, FakeOkf, "okf")
    with pytest.raises(TypeError, match="dictionary or None"):
        _knowledge_config("repo", FakeOkf, "okf")
    assert _knowledge_config(None, FakeOkf, "okf") is None

    off = CliAgentWrapper(okf=None, rag=None)
    assert off.okf is None and off.rag is None
    configured = CliAgentWrapper(
        okf={"repository": "documents"},
        rag={"database": "database.sqlite", "mode": "okf"},
    )
    assert _knowledge_config(configured.okf, FakeOkf, "okf").repository == "documents"
    assert _knowledge_config(configured.rag, FakeRag, "rag").database == "database.sqlite"


def test_cli_agent_admin_policy_never_reads_system_configuration():
    """No call to with_admin_config() without explicit override options."""
    from flow.rag.generate_goldens import cli_agent_wrapper
    code = Path(cli_agent_wrapper.__file__).read_text(encoding="utf-8")
    assert "with_admin_config(" in code
    assert "model_allowed_hosts=list(ADMIN_MODEL_ALLOWED_HOSTS)" in code
    assert "mcp_allowed_hosts=list(ADMIN_MCP_ALLOWED_HOSTS)" in code
    assert "web_allowed_hosts=list(ADMIN_WEB_ALLOWED_HOSTS)" in code
    assert "model_credentials=ADMIN_MODEL_CREDENTIALS" in code
    assert "trusted_servers=ADMIN_TRUSTED_SERVERS" in code
    assert "web_providers=ADMIN_WEB_PROVIDERS" in code
    assert "admin_config_file" not in code
    assert "load_admin_config(" not in code


def test_metric_checkpoints_resume_independently(tmp_path, monkeypatch):
    calls = []
    fail_once = True

    class Metric:
        def __init__(self, name):
            self.name = name
            self.reason = "reason"

        async def a_measure(self, case):
            nonlocal fail_once
            calls.append((self.name, case))
            if self.name == "Answer Relevancy" and fail_once:
                fail_once = False
                raise TimeoutError()
            return 0.75

    def factories(golden, response, spec, judge, threshold, tool_compare_arguments):
        assert response["actual_output"] == "identical answer"
        for name in ("Answer correctness", "Answer Relevancy"):
            yield name, golden.input, partial(Metric, name)

    monkeypatch.setattr(benchmark, "_metric_factories", factories)
    dataset = fake_dataset("q")
    agents = {"team": {"entrypoint": "team:Wrapper", "revision": "1"}}
    response = benchmark.normalize_answer("identical answer")
    answers = {"team": {
        ("q", 1): {"status": "success", "generation_id": "first", "response": response},
        ("q", 2): {"status": "success", "generation_id": "second", "response": response},
    }}
    options = dict(judge=None, judge_identity={"model": "judge"},
                   goldens_file=tmp_path / "goldens.json", output_dir=tmp_path)
    first = asyncio.run(benchmark.evaluate_agents(dataset, agents, answers, **options))
    assert len(calls) == 4  # identical text in separate runs is judged separately
    assert first["team"][("q", 1)]["Answer Relevancy"]["status"] == "error"
    calls.clear()
    second = asyncio.run(benchmark.evaluate_agents(dataset, agents, answers, **options))
    assert calls == [("Answer Relevancy", "q")]
    assert second["team"][("q", 1)]["Answer Relevancy"]["attempts"] == 2
    assert second["team"][("q", 1)]["Answer Relevancy"]["score"] == 0.75
    calls.clear()
    asyncio.run(benchmark.evaluate_agents(dataset, agents, answers, **options))
    assert not calls
    answers["team"][("q", 1)]["generation_id"] = "regenerated"
    asyncio.run(benchmark.evaluate_agents(dataset, agents, answers, **options))
    assert calls == [("Answer correctness", "q"), ("Answer Relevancy", "q")]


def test_create_judge_custom_api_key_environment(monkeypatch):
    deepeval = types.ModuleType("deepeval")
    models = types.ModuleType("deepeval.models")
    models.OpenAIModel = lambda **kwargs: kwargs
    models.OpenRouterModel = lambda **kwargs: kwargs
    models.OllamaModel = lambda **kwargs: kwargs
    monkeypatch.setitem(sys.modules, "deepeval", deepeval)
    monkeypatch.setitem(sys.modules, "deepeval.models", models)
    monkeypatch.setenv("CUSTOM_JUDGE_KEY", "test-key")
    monkeypatch.setenv("OPENAI_API_KEY", "default-openai")
    monkeypatch.setenv("OPENROUTER_API_KEY", "default-openrouter")

    assert benchmark.create_judge("openai", "model", "https://example.test/v1",
                                  "CUSTOM_JUDGE_KEY") == {
        "model": "model", "base_url": "https://example.test/v1", "api_key": "test-key",
    }
    assert benchmark.create_judge("openai", "model")["api_key"] == "default-openai"
    assert benchmark.create_judge("openrouter", "model")["api_key"] == "default-openrouter"
    assert benchmark.create_judge("openrouter", "model", None, "CUSTOM_JUDGE_KEY")["api_key"] == "test-key"
    assert benchmark.create_judge("ollama", "model") == {"model": "model"}
    assert benchmark.create_judge("ollama", "model", None, "CUSTOM_JUDGE_KEY")["headers"] == {
        "Authorization": "Bearer test-key",
    }
    monkeypatch.delenv("CUSTOM_JUDGE_KEY")
    with pytest.raises(ValueError, match="CUSTOM_JUDGE_KEY"):
        benchmark.create_judge("openai", "model", None, "CUSTOM_JUDGE_KEY")
    monkeypatch.setenv("CUSTOM_JUDGE_KEY", "  ")
    with pytest.raises(ValueError, match="CUSTOM_JUDGE_KEY"):
        benchmark.create_judge("openai", "model", None, "CUSTOM_JUDGE_KEY")


def test_windows_extended_cache_paths():
    extend = benchmark._extended_windows_path
    assert extend(r"C:\dev\evaluation") == r"\\?\C:\dev\evaluation"
    assert extend(r"\\server\share\evaluation") == r"\\?\UNC\server\share\evaluation"
    assert extend(r"\\?\C:\dev\evaluation") == r"\\?\C:\dev\evaluation"
    assert extend(r"\\?\UNC\server\share\evaluation") == r"\\?\UNC\server\share\evaluation"


def test_compact_metric_paths_keep_full_identity():
    from pathlib import PureWindowsPath

    directory = PureWindowsPath(r"C:\dev\evaluation") / "runs" / "cli-agent" / ("a" * 64) / "run_001"
    args = ("b" * 64, "c" * 64, "d" * 64, "Answer correctness")
    compact, legacy = benchmark._metric_paths(directory, *args)
    assert len(str(compact)) < 240
    assert len(str(legacy)) > 260
    assert len(compact.stem) == 64
    for i, replacement in enumerate(("e" * 64, "f" * 64, "0" * 64, "Faithfulness")):
        changed = list(args)
        changed[i] = replacement
        assert benchmark._metric_paths(directory, *changed)[0] != compact


def test_legacy_metric_checkpoint_reused_in_compact_layout(tmp_path, monkeypatch):
    dataset = fake_dataset("q")
    spec = {"entrypoint": "team:Wrapper", "revision": "1"}
    agents = {"team": spec}
    response = benchmark.normalize_answer("answer")
    answer_record = {"status": "success", "generation_id": "first", "response": response}
    answers = {"team": {("q", 1): answer_record}}
    judge_identity = {"model": "judge"}
    goldens_file = tmp_path / "goldens.json"
    run = benchmark._run_dir("team", spec, 1, goldens_file=goldens_file,
                             output_dir=tmp_path, cache_epoch="")
    judge_key = benchmark._judge_fingerprint(judge_identity, spec, 0.7, False)
    generation_key = benchmark._digest(["first", response, None])
    compact, legacy = benchmark._metric_paths(
        run, judge_key, benchmark._golden_key(dataset.goldens[0]),
        generation_key, "Answer correctness",
    )
    record = {"status": "success", "score": 0.75, "attempts": 1}
    benchmark.save_response(legacy, record)
    calls = []

    class Metric:
        async def a_measure(self, case):
            calls.append(case)
            return 0.9

    monkeypatch.setattr(benchmark, "_metric_factories", lambda *args: [
        ("Answer correctness", "q", Metric),
    ])
    options = dict(judge=None, judge_identity=judge_identity,
                   goldens_file=goldens_file, output_dir=tmp_path)
    result = asyncio.run(benchmark.evaluate_agents(dataset, agents, answers, **options))
    assert result["team"][("q", 1)]["Answer correctness"] == record
    assert benchmark._read_record(compact) == record
    assert calls == []
    asyncio.run(benchmark.evaluate_agents(dataset, agents, answers, **options,
                                          fresh_evaluation=True))
    assert calls == ["q"]
    assert benchmark._read_record(compact)["score"] == 0.9
    calls.clear()
    asyncio.run(benchmark.evaluate_agents(dataset, agents, answers, **options))
    assert calls == []


def test_offline_answers_read_only_even_when_fresh(tmp_path, monkeypatch):
    dataset = fake_dataset("success", "failed", "missing", "invalid", "legacy")
    spec = {"entrypoint": "team:Wrapper", "revision": "1"}
    agents = {"team": spec}
    options = dict(goldens_file=tmp_path / "goldens.json", output_dir=tmp_path,
                   num_runs=1, reuse_legacy_responses=True)
    directory = benchmark._run_dir(
        "team", spec, 1, goldens_file=options["goldens_file"],
        output_dir=tmp_path, cache_epoch="",
    )
    success = {"status": "success", "attempts": 2, "generation_id": "original",
               "response": benchmark.normalize_answer("cached answer")}
    failure = {"status": "error", "attempts": 3, "error": "TimeoutError"}
    for golden, record in zip(dataset.goldens, (success, failure, None, {"status": "success"})):
        if record is not None:
            benchmark.save_response(
                directory / "responses" / f"{benchmark._golden_key(golden)}.json", record,
            )
    benchmark.save_response(
        benchmark.response_file("team", spec, dataset.goldens[-1],
                                goldens_file=options["goldens_file"], output_dir=tmp_path),
        benchmark.normalize_answer("unimported legacy answer"),
    )

    def forbidden(*args, **kwargs):
        pytest.fail("offline mode must not instantiate a wrapper or write a checkpoint")

    monkeypatch.setattr(benchmark, "create_wrapper", forbidden)
    monkeypatch.setattr(benchmark, "save_response", forbidden)
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    responses, failures = asyncio.run(benchmark.ask_agents(
        dataset, agents, **options, offline=True, fresh_responses=True,
    ))
    assert responses == {"team": {("success", 1): success}}
    assert failures == {"team": {("failed", 1): failure}}
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before


def test_offline_metrics_read_legacy_and_pending_without_writes(tmp_path, monkeypatch):
    dataset = fake_dataset("q")
    spec = {"entrypoint": "team:Wrapper", "revision": "1"}
    agents = {"team": spec}
    response = benchmark.normalize_answer({
        "answer": "cached answer", "retrieval_context": ["source text"],
    })
    answer = {"status": "success", "generation_id": "original", "response": response}
    answers = {"team": {("q", 1): answer}}
    judge_identity = {"model": "judge"}
    goldens_file = tmp_path / "goldens.json"
    run = benchmark._run_dir("team", spec, 1, goldens_file=goldens_file,
                             output_dir=tmp_path, cache_epoch="")
    judge_key = benchmark._judge_fingerprint(judge_identity, spec, 0.7, False)
    generation_key = benchmark._digest(["original", response, None])
    success = {"status": "success", "score": 0.8, "attempts": 1}
    failure = {"status": "error", "attempts": 2, "error": "TimeoutError"}
    legacy_success = {"status": "success", "score": 0.6, "attempts": 3}
    for name, record, use_legacy in (
        ("Answer correctness", success, False),
        ("Answer Relevancy", failure, False),
        ("Faithfulness", legacy_success, True),
        ("Contextual Recall", {"status": "success", "score": 2}, False),
    ):
        paths = benchmark._metric_paths(run, judge_key, benchmark._golden_key(dataset.goldens[0]),
                                        generation_key, name)
        benchmark.save_response(paths[int(use_legacy)], record)

    def forbidden(*args, **kwargs):
        pytest.fail("offline mode must not instantiate a metric or write a checkpoint")

    names = ("Answer correctness", "Answer Relevancy", "Faithfulness",
             "Contextual Recall", "Contextual Precision", "Uncertainty calibration")
    monkeypatch.setattr(benchmark, "_metric_factories",
                        lambda *args: [(name, None, forbidden) for name in names])
    monkeypatch.setattr(benchmark, "save_response", forbidden)
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    result = asyncio.run(benchmark.evaluate_agents(
        dataset, agents, answers, judge=None, judge_identity=judge_identity,
        goldens_file=goldens_file, output_dir=tmp_path,
        offline=True, fresh_evaluation=True,
    ))
    metrics = result["team"][("q", 1)]
    assert metrics["Answer correctness"] == success
    assert metrics["Answer Relevancy"] == failure
    assert metrics["Faithfulness"] == legacy_success
    for name in ("Contextual Recall", "Contextual Precision", "Uncertainty calibration"):
        assert metrics[name] == {"status": "pending", "attempts": 0}
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before


def test_notebook_offline_flag_is_forwarded_to_both_stages():
    code = notebook_text()
    assert "OFFLINE = False" in code
    assert "judge = None if OFFLINE else create_judge(" in code
    assert code.count("offline=OFFLINE") == 2
