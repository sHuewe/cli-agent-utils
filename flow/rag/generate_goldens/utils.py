"""Shared benchmark stages. No agent-specific SDK dependencies.

Functions take configuration explicitly; reset_agent is a Jupyter convenience
that reads the live notebook settings. Run checkpoints are independent of DeepEval's global cache.
"""
from __future__ import annotations

import asyncio
import hashlib
import importlib
import importlib.util
import inspect
import math
import shutil
import statistics
import uuid
from importlib.metadata import PackageNotFoundError, version
import json
import os
import re
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol


def create_dataset(goldens_file, max_cases=None, *, start_case=0):
    """Load a Golden slice without changing the source dataset."""
    from deepeval.dataset import EvaluationDataset

    if type(start_case) is not int or start_case < 0:
        raise ValueError("start_case must be a nonnegative integer")
    if max_cases is not None and (type(max_cases) is not int or max_cases < 1):
        raise ValueError("max_cases must be a positive integer or None")
    dataset = EvaluationDataset()
    dataset.add_goldens_from_json_file(str(goldens_file))
    if start_case or max_cases is not None:
        end = None if max_cases is None else start_case + max_cases
        dataset = EvaluationDataset(goldens=dataset.goldens[start_case:end])
    if not dataset.goldens:
        raise ValueError("The shared Golden set is empty")
    if len({g.additional_metadata["golden_id"] for g in dataset.goldens}) != len(dataset.goldens):
        raise ValueError("Duplicate golden_id in the dataset")
    return dataset


def validate_agents(agents):
    if not agents or any(not re.fullmatch(r"[a-z][a-z0-9_-]{0,40}", name) for name in agents):
        raise ValueError("Agent IDs must be unique lowercase identifiers")
    for name, spec in agents.items():
        if not isinstance(spec, dict):
            raise TypeError(f"{name}: agent specification must be a dictionary")
        if not isinstance(spec.get("entrypoint"), str) or not spec["entrypoint"].strip():
            raise ValueError(f"{name}: entrypoint is required")
        if not isinstance(spec.get("revision"), str) or not spec["revision"].strip():
            raise ValueError(f"{name}: nonempty revision is required for cache correctness")
        style = spec.get("style_criteria")
        if style is not None and (not isinstance(style, str) or not style.strip()):
            raise ValueError(f"{name}: style_criteria must be text or None")
        kwargs = spec.get("kwargs", {})
        if not isinstance(kwargs, dict) or not all(
            isinstance(k, str) for k in kwargs
        ):
            raise ValueError(f"{name}: kwargs must be a dictionary with string keys")
        try:
            json.dumps(kwargs, sort_keys=True, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name}: kwargs must be JSON-serializable for caching") from exc
        cache_files = spec.get("cache_files", [])
        if (not isinstance(cache_files, (list, tuple)) or len(cache_files) > 32
                or any(not isinstance(p, str) or not p.strip() for p in cache_files)):
            raise ValueError(f"{name}: cache_files must list up to 32 file paths")


def create_judge(provider, model, base_url=None, api_key_env=None):
    """Construct the independent DeepEval judge using an optional key env name.

    OpenAI/OpenRouter retain their provider defaults. Ollama uses no explicit
    credentials by default; an explicit key is sent as a bearer header.
    Never put the key itself into the benchmark configuration or fingerprints.
    """
    from deepeval.models import OpenAIModel, OpenRouterModel, OllamaModel

    if provider not in {"openai", "openrouter", "ollama"}:
        raise ValueError(f"Unsupported judge provider: {provider}")
    if provider == "openrouter" and base_url:
        raise ValueError("OpenRouter uses its fixed endpoint")
    if api_key_env is None:
        api_key_env = {
            "openai": "OPENAI_API_KEY",
            "openrouter": "OPENROUTER_API_KEY",
        }.get(provider)
    api_key = None
    if api_key_env is not None:
        if not isinstance(api_key_env, str) or not api_key_env.strip():
            raise ValueError("api_key_env must be a nonempty environment variable name")
        api_key = os.environ.get(api_key_env)
        if not api_key or not api_key.strip():
            raise ValueError(f"Judge API key environment variable {api_key_env!r} is missing or empty")
    if provider == "openrouter":
        return OpenRouterModel(model=model, api_key=api_key)
    if provider == "openai":
        return OpenAIModel(
            model=model, api_key=api_key,
            **({"base_url": base_url} if base_url else {}),
        )
    return OllamaModel(
        model=model,
        **({"base_url": base_url} if base_url else {}),
        **({"headers": {"Authorization": f"Bearer {api_key}"}} if api_key is not None else {}),
    )


class AgentWrapper(Protocol):
    """Small lifecycle expected from all benchmark participants.

    answer() must isolate each Golden question from previous conversations.
    """
    async def start(self) -> None: ...
    async def answer(self, question: str) -> str | Mapping: ...
    async def close(self) -> None: ...


def create_wrapper(spec, *, notebook_dir) -> AgentWrapper:
    """Construct any team's installed wrapper class, without SDK knowledge."""
    entrypoint = spec["entrypoint"]
    if entrypoint.count(":") != 1:
        raise ValueError("entrypoint must be 'python.module:WrapperClass'")
    module_name, class_name = entrypoint.split(":", 1)
    if not module_name or not all(part.isidentifier() for part in module_name.split(".")):
        raise ValueError(f"Invalid wrapper module: {entrypoint!r}")
    if not class_name.isidentifier():
        raise ValueError(f"Invalid wrapper class: {entrypoint!r}")
    # A single-name module beside the notebook can be loaded directly even
    # when the kernel was launched at the repository root. Installed team
    # modules (including dotted package paths) use regular Python imports.
    sibling = notebook_dir / f"{module_name}.py" if "." not in module_name else None
    if sibling is not None and sibling.is_file():
        # A stable, private name avoids colliding with installed packages.
        # Dataclasses and other decorators resolve cls.__module__ via
        # sys.modules during import, so registration must precede execution.
        sibling_name = (
            f"_benchmark_sibling_{module_name}_"
            f"{hashlib.sha256(str(sibling.resolve()).encode('utf-8')).hexdigest()[:16]}"
        )
        module = sys.modules.get(sibling_name)
        if module is None:
            module_spec = importlib.util.spec_from_file_location(sibling_name, sibling)
            if module_spec is None or module_spec.loader is None:
                raise ImportError(f"Unable to load benchmark wrapper: {sibling}")
            module = importlib.util.module_from_spec(module_spec)
            sys.modules[sibling_name] = module
            try:
                module_spec.loader.exec_module(module)
            except BaseException:
                # Do not leave an incompletely imported module behind.
                sys.modules.pop(sibling_name, None)
                raise
    else:
        module = importlib.import_module(module_name)
    wrapper_class = getattr(module, class_name)
    if not inspect.isclass(wrapper_class):
        raise TypeError(f"{entrypoint}: entrypoint must refer to a wrapper class")
    wrapper = wrapper_class(**spec.get("kwargs", {}))
    for method in ("start", "answer", "close"):
        if not callable(getattr(wrapper, method, None)):
            raise TypeError(f"{entrypoint}: missing {method}()")
    return wrapper


def normalize_tool_calls(value):
    """None means no telemetry; [] means telemetry confirms zero calls.

    input_parameters is optional and may be sensitive. Some wrappers
    explicitly opt into diagnostic capture; data is cached privately.
    """
    if value is None:
        return None
    if not isinstance(value, (list, tuple)):
        raise ValueError("tools_called must be a list or None")
    normalized = []
    for tool in value:
        if not isinstance(tool, Mapping):
            raise ValueError("each tools_called entry must be a mapping")
        name = tool.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("tools_called entries require a nonempty name")
        entry = {"name": name}
        if "input_parameters" in tool:
            params = tool["input_parameters"]
            if params is not None and not isinstance(params, dict):
                raise ValueError("input_parameters must be a dictionary or None")
            if params is not None:
                entry["input_parameters"] = params
        for key in ("call_id", "status"):
            if key in tool and tool[key] is not None:
                if not isinstance(tool[key], str):
                    raise ValueError(f"tools_called.{key} must be a string")
                entry[key] = tool[key]
        if "arguments_truncated" in tool:
            if not isinstance(tool["arguments_truncated"], bool):
                raise ValueError("tools_called.arguments_truncated must be a bool")
            entry["arguments_truncated"] = tool["arguments_truncated"]
        if "duration_ms" in tool and tool["duration_ms"] is not None:
            duration = tool["duration_ms"]
            if (isinstance(duration, bool) or not isinstance(duration, (int, float))
                    or not 0 <= duration < float("inf")):
                raise ValueError("tools_called.duration_ms must be finite and nonnegative")
            entry["duration_ms"] = duration
        # Validate data before it enters our JSON cache; never stringify
        # unknown objects or silently drop argument values.
        try:
            json.dumps(entry, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("tools_called must be JSON-serializable") from exc
        normalized.append(entry)
    return normalized


def normalize_answer(value):
    """Accepted: str or {answer, retrieval_context?, tools_called?}."""
    if isinstance(value, str):
        answer, context, tools = value, None, None
    elif isinstance(value, Mapping):
        answer = value.get("answer")
        context = value.get("retrieval_context")
        tools = normalize_tool_calls(value.get("tools_called"))
    else:
        raise TypeError("Agent must return a string or an answer mapping")
    if (not isinstance(answer, str) or not answer.strip()
            or answer.strip() == "(The model did not produce an answer.)"):
        raise ValueError("Agent returned an empty answer")
    if context is not None:
        if (not isinstance(context, (list, tuple))
                or any(
                    not isinstance(part, str) or not part.strip()
                    for part in context
                )):
            raise ValueError("retrieval_context must be a list of nonempty strings")
        # No passages is a valid retrieval outcome, not an agent failure.
        context = list(context) or None
    return {
        "actual_output": answer,
        "retrieval_context": context,
        "tools_called": tools,
    }

async def invoke_agent(wrapper, question, *, timeout_seconds):
    """Timeout and normalize one independent Golden question."""
    result = wrapper.answer(question)
    if not inspect.isawaitable(result):
        raise TypeError("AgentWrapper.answer must be async")
    return normalize_answer(await asyncio.wait_for(result, timeout=timeout_seconds))


def agent_fingerprint(name, spec, *, goldens_file, cache_epoch=""):
    """Generic identity for any team's wrapper; no agent-specific imports."""
    digest = hashlib.sha256(json.dumps({
        "name": name, "entrypoint": spec["entrypoint"],
        "revision": spec["revision"],
        "kwargs": spec.get("kwargs", {}),
        "cache_files": spec.get("cache_files", []),
        "response_schema_version": 4,
        "goldens_file": str(goldens_file),
        # A relative agent workspace such as "." resolves from the kernel
        # cwd, which can differ even with the same notebook and Goldens.
        "kernel_cwd": str(Path.cwd().resolve()),
        "epoch": cache_epoch,
    }, sort_keys=True, allow_nan=False).encode("utf-8"))
    for filename in sorted(spec.get("cache_files", [])):
        filepath = Path(filename).expanduser()
        if filepath.is_symlink():
            raise ValueError(f"Refusing symlink cache file: {filename}")
        filepath = filepath.resolve(strict=True)
        if not filepath.is_file() or filepath.stat().st_size > 1024 * 1024:
            raise ValueError(f"cache_files must reference regular files <= 1 MiB: {filename}")
        digest.update(str(filepath).encode("utf-8"))
        digest.update(filepath.read_bytes())
    return digest.hexdigest()

def response_file(agent_id, spec, golden, *, goldens_file, output_dir, cache_epoch=""):
    key = hashlib.sha256(json.dumps([
        agent_fingerprint(agent_id, spec, goldens_file=goldens_file, cache_epoch=cache_epoch),
        golden.additional_metadata["golden_id"],
        golden.input, golden.expected_output,
    ], ensure_ascii=False).encode("utf-8")).hexdigest()
    return _cache_path(output_dir) / "responses" / f"{key}.json"


def read_cached_response(path):
    path = _cache_path(path)
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 16_000_000:
        return None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(record, dict):
            return normalize_answer({
                "answer": record.get("actual_output"),
                "retrieval_context": record.get("retrieval_context"),
                "tools_called": record.get("tools_called"),
            })
    except (ValueError, TypeError, OSError):
        pass
    return None


def save_response(path, response):
    path = _cache_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent,
            prefix=".response-", suffix=".tmp", delete=False,
        ) as stream:
            temporary = Path(stream.name)
            os.chmod(temporary, 0o600)
            json.dump(response, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


async def close_wrapper(wrapper, *, timeout_seconds):
    """Best-effort cleanup; never conceal an answer exception."""
    if wrapper is None:
        return
    try:
        result = wrapper.close()
        if not inspect.isawaitable(result):
            raise TypeError("AgentWrapper.close must be async")
        await asyncio.wait_for(result, timeout=timeout_seconds)
    except Exception as error:
        print(f"Wrapper cleanup failed: {type(error).__name__}")


METRIC_NAMES = (
    "Answer correctness", "Answer Relevancy", "Faithfulness",
    "Contextual Recall", "Contextual Precision", "Uncertainty calibration",
    "Style compliance", "Tool Correctness",
)


def _digest(value):
    return hashlib.sha256(json.dumps(
        value, sort_keys=True, ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")).hexdigest()


def _golden_key(golden):
    return _digest([golden.additional_metadata["golden_id"],
                    golden.input, golden.expected_output])


def _extended_windows_path(absolute_path):
    """Convert an absolute Windows drive or UNC path to its extended form."""
    if absolute_path.startswith(("\\\\?\\", "\\\\.\\")):
        return absolute_path
    if absolute_path.startswith("\\\\"):
        return "\\\\?\\UNC\\" + absolute_path[2:]
    return "\\\\?\\" + absolute_path


def _cache_path(path):
    """Use extended-length paths for cache I/O on Windows, not for identities."""
    if os.name == "nt":
        return Path(_extended_windows_path(os.path.abspath(os.fspath(path))))
    return Path(path)


def _agent_dir(agent_id, output_dir):
    if not isinstance(agent_id, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,40}", agent_id):
        raise ValueError(f"Invalid agent ID: {agent_id!r}")
    root = _cache_path(output_dir) / "runs"
    path = root / agent_id
    if root.is_symlink() or path.is_symlink():
        raise ValueError("Refusing symlink run cache directory")
    return path


def _run_dir(agent_id, spec, run_id, *, goldens_file, output_dir, cache_epoch):
    fingerprint = agent_fingerprint(
        agent_id, spec, goldens_file=goldens_file, cache_epoch=cache_epoch,
    )
    return _agent_dir(agent_id, output_dir) / fingerprint / f"run_{run_id:03d}"


def _read_record(path):
    path = _cache_path(path)
    if path.is_symlink():
        raise ValueError(f"Refusing symlink checkpoint: {path}")
    if not path.is_file():
        return None
    if path.stat().st_size > 16_000_000:
        return None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        return record if isinstance(record, dict) else None
    except (ValueError, OSError):
        return None


def _attempt(record):
    value = (record or {}).get("attempts", 0)
    return value + 1 if type(value) is int and value >= 0 else 1


def _valid_answer(record):
    if not record or record.get("status") != "success":
        return False
    if not isinstance(record.get("generation_id"), str):
        return False
    try:
        response = record["response"]
        normalize_answer({
            "answer": response["actual_output"],
            "retrieval_context": response.get("retrieval_context"),
            "tools_called": response.get("tools_called"),
        })
        return True
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


async def ask_agents(
    dataset, agents, *, goldens_file, output_dir, notebook_dir=None,
    timeout_seconds=600, fresh_responses=False, cache_epoch="", num_runs=1,
    reuse_legacy_responses=True, offline=False,
):
    """Return records keyed by agent and (golden_id, run_id).

    Each missing or failed answer is attempted once per call. A completed
    answer is never regenerated unless explicitly requested. Offline mode
    only reads existing run checkpoints, even when fresh_responses is set.
    It does not import unversioned legacy responses or write any checkpoints.
    """
    validate_agents(agents)
    if type(num_runs) is not int or num_runs < 1:
        raise ValueError("num_runs must be a positive integer")
    output_dir = _cache_path(output_dir)
    notebook_dir = Path(notebook_dir) if notebook_dir is not None else Path(__file__).resolve().parent
    all_responses, all_failures = {}, {}
    for agent_id, spec in agents.items():
        responses, failures = {}, {}
        all_responses[agent_id], all_failures[agent_id] = responses, failures
        for run_id in range(1, num_runs + 1):
            directory = _run_dir(agent_id, spec, run_id, goldens_file=goldens_file,
                                 output_dir=output_dir, cache_epoch=cache_epoch)
            wrapper = None
            try:
                for golden in dataset.goldens:
                    key = (golden.additional_metadata["golden_id"], run_id)
                    path = directory / "responses" / f"{_golden_key(golden)}.json"
                    previous = _read_record(path)
                    if offline:
                        if _valid_answer(previous):
                            responses[key] = previous
                        elif previous and previous.get("status") == "error":
                            failures[key] = previous
                        continue
                    if not fresh_responses and _valid_answer(previous):
                        responses[key] = previous
                        continue
                    if (run_id == 1 and reuse_legacy_responses and not fresh_responses
                            and not path.exists()):
                        legacy = read_cached_response(response_file(
                            agent_id, spec, golden, goldens_file=goldens_file,
                            output_dir=output_dir, cache_epoch=cache_epoch,
                        ))
                        if legacy is not None:
                            record = {"status": "success", "attempts": 1,
                                      "generation_id": uuid.uuid4().hex,
                                      "response": legacy, "legacy_import": True}
                            save_response(path, record)
                            responses[key] = record
                            continue
                    try:
                        if wrapper is None:
                            wrapper = create_wrapper(spec, notebook_dir=notebook_dir)
                            started = wrapper.start()
                            if not inspect.isawaitable(started):
                                raise TypeError("AgentWrapper.start must be async")
                            await asyncio.wait_for(started, timeout=timeout_seconds)
                        response = await invoke_agent(wrapper, golden.input,
                                                      timeout_seconds=timeout_seconds)
                        record = {"status": "success", "attempts": _attempt(previous),
                                  "generation_id": uuid.uuid4().hex, "response": response}
                    except Exception as error:
                        record = {"status": "error", "attempts": _attempt(previous),
                                  "error": type(error).__name__}
                        save_response(path, record)
                        failures[key] = record
                        print(f"{agent_id} run {run_id} Golden {key[0]}: {record['error']}")
                        await close_wrapper(wrapper, timeout_seconds=timeout_seconds)
                        wrapper = None
                        continue
                    save_response(path, record)
                    responses[key] = record
            finally:
                await close_wrapper(wrapper, timeout_seconds=timeout_seconds)
        print(f"{agent_id}: {len(responses)}/{len(dataset.goldens) * num_runs} answered; "
              f"{len(failures)} failed")
    return all_responses, all_failures


def _metric_factories(golden, response, spec, judge, threshold, tool_compare_arguments):
    """Yield a fresh metric factory and its actual test case for each applicable metric."""
    from deepeval.metrics import (
        GEval, AnswerRelevancyMetric, FaithfulnessMetric,
        ContextualRecallMetric, ContextualPrecisionMetric, ToolCorrectnessMetric,
    )
    from deepeval.test_case import LLMTestCase, SingleTurnParams, ToolCall, ToolCallParams

    base = {"input": golden.input, "expected_output": golden.expected_output,
            "actual_output": response["actual_output"]}
    answer = LLMTestCase(**base)
    options = {"model": judge, "threshold": threshold}
    yield "Answer correctness", answer, lambda: GEval(
        name="Answer correctness",
        criteria=(
            "Judge factual correctness and completeness against the fixed reference. "
            "Accept paraphrases, short or detailed answers equally when all "
            "necessary facts and caveats are preserved. Penalize invented facts."
        ),
        evaluation_params=[SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT,
                           SingleTurnParams.EXPECTED_OUTPUT], **options,
    )
    yield "Answer Relevancy", answer, lambda: AnswerRelevancyMetric(**options)
    if spec.get("style_criteria"):
        yield "Style compliance", answer, lambda: GEval(
            name="Style compliance",
            criteria="Score only response style, not factual correctness. Goal: " + spec["style_criteria"],
            evaluation_params=[SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT],
            **options,
        )
    if response["retrieval_context"]:
        retrieval = LLMTestCase(**base, retrieval_context=response["retrieval_context"])
        yield "Faithfulness", retrieval, lambda: FaithfulnessMetric(**options)
        yield "Contextual Recall", retrieval, lambda: ContextualRecallMetric(**options)
        yield "Contextual Precision", retrieval, lambda: ContextualPrecisionMetric(**options)
        yield "Uncertainty calibration", retrieval, lambda: GEval(
            name="Uncertainty calibration",
            criteria=(
                "Using the actual retrieved passages, assess justified "
                "confidence or limitations in the answer. Penalize unsupported "
                "claims and unnecessary refusal when retrieved evidence supports "
                "an answer. The reference is the factual target, NOT proof that "
                "the agent retrieved it."
            ),
            evaluation_params=[SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT,
                               SingleTurnParams.EXPECTED_OUTPUT, SingleTurnParams.RETRIEVAL_CONTEXT],
            **options,
        )
    if response["tools_called"] is not None and golden.expected_tools is not None:
        tools = LLMTestCase(
            **base,
            tools_called=[
                ToolCall(name=call["name"], **(
                    {"input_parameters": call["input_parameters"]}
                    if "input_parameters" in call else {}
                )) for call in response["tools_called"]
            ],
            expected_tools=golden.expected_tools,
        )
        yield "Tool Correctness", tools, lambda: ToolCorrectnessMetric(
            evaluation_params=[ToolCallParams.INPUT_PARAMETERS] if tool_compare_arguments else [],
            **options,
        )


def _judge_fingerprint(judge_identity, spec, threshold, tool_compare_arguments):
    try:
        deepeval_version = version("deepeval")
    except PackageNotFoundError:
        deepeval_version = "unknown"
    return _digest({
        "judge": judge_identity, "threshold": threshold,
        "style": spec.get("style_criteria"),
        "tool_compare_arguments": tool_compare_arguments,
        "deepeval_version": deepeval_version, "metric_schema_version": 1,
    })


def _metric_paths(directory, judge_key, golden_key, generation_key, name):
    """Return compact and legacy paths; keep the entire SHA-256 identity."""
    root = directory / "evaluations"
    key = _digest([judge_key, golden_key, generation_key, name])
    compact = root / f"{key}.json"
    legacy = root / judge_key / golden_key / generation_key / (
        name.lower().replace(" ", "_") + ".json"
    )
    return compact, legacy


def _valid_metric(record):
    if not record or record.get("status") != "success":
        return False
    score = record.get("score")
    return type(score) in (float, int) and math.isfinite(score) and 0 <= score <= 1


async def evaluate_agents(
    dataset, agents, all_responses, *, judge, judge_identity, goldens_file,
    output_dir, threshold=0.7, fresh_evaluation=False,
    tool_compare_arguments=False, cache_epoch="", judge_timeout_seconds=600,
    offline=False,
):
    """Independently judge each run/metric; no global DeepEval cache.

    A metric is checkpointed immediately. Errors are retried on the next
    invocation; successful metrics are not recomputed. Sequential evaluation
    intentionally avoids shared gather deadlines and concurrent API bursts.
    Offline mode only reads existing evaluations, including legacy metric
    checkpoints, without instantiating metrics, calling the judge or writing.
    Missing or invalid metrics are reported as pending in memory.
    """
    if not math.isfinite(judge_timeout_seconds) or judge_timeout_seconds <= 0:
        raise ValueError("judge_timeout_seconds must be finite and positive")
    evaluation_results = {}
    for agent_id, spec in agents.items():
        results = evaluation_results[agent_id] = {}
        judge_key = _judge_fingerprint(judge_identity, spec, threshold, tool_compare_arguments)
        for golden in dataset.goldens:
            golden_id = golden.additional_metadata["golden_id"]
            for key, answer_record in all_responses[agent_id].items():
                if key[0] != golden_id or not _valid_answer(answer_record):
                    continue
                run_id = key[1]
                directory = _run_dir(agent_id, spec, run_id, goldens_file=goldens_file,
                                     output_dir=output_dir, cache_epoch=cache_epoch)
                response = answer_record["response"]
                # Tool expectations are not part of legacy response keys.
                expected_tools = None if golden.expected_tools is None else [
                    tool.model_dump(mode="json") for tool in golden.expected_tools
                ]
                generation_key = _digest([answer_record["generation_id"], response, expected_tools])
                golden_key = _golden_key(golden)
                metrics = results[key] = {}
                for name, case, factory in _metric_factories(
                    golden, response, spec, judge, threshold, tool_compare_arguments,
                ):
                    path, legacy_path = _metric_paths(
                        directory, judge_key, golden_key, generation_key, name,
                    )
                    previous = _read_record(path)
                    # Preserve existing evaluations without making the old layout
                    # authoritative after a fresh run or a failed new attempt.
                    from_legacy = previous is None and not path.exists()
                    if from_legacy:
                        previous = _read_record(legacy_path)
                    if offline:
                        if _valid_metric(previous):
                            metrics[name] = previous
                        elif previous and previous.get("status") == "error":
                            metrics[name] = previous
                        else:
                            metrics[name] = {"status": "pending", "attempts": 0}
                        continue
                    if not fresh_evaluation and _valid_metric(previous):
                        if from_legacy:
                            save_response(path, previous)
                        metrics[name] = previous
                        continue
                    try:
                        metric = factory()
                        score = await asyncio.wait_for(
                            metric.a_measure(case), timeout=judge_timeout_seconds,
                        )
                        if getattr(metric, "error", None) or score is None:
                            raise ValueError("Judge did not return a valid score")
                        score = float(score)
                        if not math.isfinite(score) or not 0 <= score <= 1:
                            raise ValueError("Judge score out of range")
                        record = {"status": "success", "score": score,
                                  "attempts": _attempt(previous),
                                  "reason": getattr(metric, "reason", None)}
                    except Exception as error:
                        record = {"status": "error", "attempts": _attempt(previous),
                                  "error": type(error).__name__}
                        print(f"{agent_id} run {run_id} Golden {golden_id} {name}: {record['error']}")
                    save_response(path, record)
                    metrics[name] = record
        print(f"{agent_id}: {sum(_valid_metric(m) for case in results.values() for m in case.values())} "
              "successful metric evaluations")
    return evaluation_results


def summarize_runs(dataset, all_responses, all_failures, evaluation_results, *, num_runs):
    """One row per requested agent/Golden/run, including missing results."""
    import pandas as pd

    rows = []
    for agent_id, responses in all_responses.items():
        for golden in dataset.goldens:
            golden_id = golden.additional_metadata["golden_id"]
            for run_id in range(1, num_runs + 1):
                key = (golden_id, run_id)
                record = responses.get(key)
                failure = all_failures.get(agent_id, {}).get(key)
                answered = _valid_answer(record)
                response = record["response"] if answered else {}
                tools = response.get("tools_called")
                metrics = evaluation_results.get(agent_id, {}).get(key, {})
                row = {
                    "agent": agent_id, "golden_id": golden_id, "run_id": run_id,
                    "answered": int(answered), "agent_failures": int(failure is not None),
                    "answer_attempts": (record if answered else failure or {}).get("attempts", 0),
                    "agent_error": (failure or {}).get("error"),
                    "tool_telemetry_cases": int(tools is not None),
                    "total_tool_calls": len(tools or []),
                    "tool_error_calls": sum(t.get("status") in {"error", "failed", "interrupted"} for t in tools or []),
                    "tool_calls_with_arguments": sum("input_parameters" in t for t in tools or []),
                }
                for name in METRIC_NAMES:
                    metric = metrics.get(name)
                    row[name] = metric["score"] if _valid_metric(metric) else None
                    row[name + " status"] = (
                        metric["status"] if metric else
                        "not_applicable" if answered and key in evaluation_results.get(agent_id, {})
                        else "pending" if answered else "no_response"
                    )
                    row[name + " attempts"] = (metric or {}).get("attempts", 0)
                rows.append(row)
    return pd.DataFrame(rows)


_COUNT_COLUMNS = (
    "answered", "agent_failures", "answer_attempts", "tool_telemetry_cases",
    "total_tool_calls", "tool_error_calls", "tool_calls_with_arguments",
)


def summarize_goldens(run_df, *, threshold=0.7):
    """One row per agent/Golden; scores exclude missing and failed evaluations."""
    import pandas as pd

    rows = []
    for (agent_id, golden_id), group in run_df.groupby(["agent", "golden_id"], sort=False):
        row = {"agent": agent_id, "golden_id": golden_id, "runs": len(group)}
        row.update({name: int(group[name].sum()) for name in _COUNT_COLUMNS})
        for name in METRIC_NAMES:
            values = [float(v) for v in group[name].dropna()]
            row[name] = statistics.mean(values) if values else None
            row[name + " std"] = statistics.stdev(values) if len(values) > 1 else None
            row[name + " median"] = statistics.median(values) if values else None
            row[name + " min"] = min(values) if values else None
            row[name + " max"] = max(values) if values else None
            row[name + " pass_rate"] = sum(v >= threshold for v in values) / len(values) if values else None
            row[name + " judged"] = len(values)
            row[name + " judge_errors"] = int((group[name + " status"] == "error").sum())
        rows.append(row)
    return pd.DataFrame(rows)


def summarize_agents(golden_df):
    """Equal-weight mean across Goldens; std is the mean within-Golden sample std."""
    import pandas as pd

    rows = []
    for agent_id, group in golden_df.groupby("agent", sort=False):
        row = {"agent": agent_id, "goldens": len(group),
               "runs": int(group["runs"].sum())}
        row.update({name: int(group[name].sum()) for name in _COUNT_COLUMNS})
        for name in METRIC_NAMES:
            for suffix in ("", " std", " pass_rate"):
                values = group[name + suffix].dropna()
                row[name + suffix] = float(values.mean()) if len(values) else None
            for suffix in (" judged", " judge_errors"):
                row[name + suffix] = int(group[name + suffix].sum())
        rows.append(row)
    return pd.DataFrame(rows)


_SIGNATURE_FIELDS = (
    "input", "expected_output", "actual_output", "context", "retrieval_context",
)


def _signature(case, serialize):
    return serialize({field: case.get(field) for field in _SIGNATURE_FIELDS})


def _reset_agent(agent_id, namespace, *, dataset_factory, manager, serialize):
    spec = namespace["AGENTS"][agent_id]
    from functools import partial

    checkpoint_for = partial(
        response_file,
        goldens_file=namespace["GOLDENS_FILE"],
        output_dir=_cache_path(namespace["OUTPUT_DIR"]),
        cache_epoch=namespace.get("CACHE_EPOCH", ""),
    )

    # Do not use the possibly sliced dataset in the notebook.
    dataset = dataset_factory()
    dataset.add_goldens_from_json_file(str(namespace["GOLDENS_FILE"]))
    paths = set()
    signatures = set()
    for golden in dataset.goldens:
        path = Path(checkpoint_for(agent_id, spec, golden))
        if path.is_symlink():
            raise ValueError(f"Refusing symlink response checkpoint: {path}")
        if not path.exists():
            continue
        response = read_cached_response(path)
        if response is None:
            raise ValueError(f"Cannot identify evaluation entries for invalid response checkpoint: {path}")
        paths.add(path)
        for context in (None, response["retrieval_context"]):
            signatures.add(_signature({
                "input": golden.input,
                "expected_output": golden.expected_output,
                "actual_output": response["actual_output"],
                "context": None,
                "retrieval_context": context,
            }, serialize))

    # Prepare and validate both cache updates before deleting response files.
    # Match the test-case payload, regardless of judge hyperparameters.
    updates = []
    deleted_evaluations = 0
    if signatures:
        for path in dict.fromkeys((
            Path(manager.cache_file_name),
            Path(manager.temp_cache_file_name),
        )):
            if path.is_symlink():
                raise ValueError(f"Refusing symlink DeepEval cache: {path}")
            if not path.exists():
                continue
            cache = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(cache, dict) or not isinstance(
                cache.get("test_cases_lookup_map"), dict
            ):
                raise ValueError(f"Unsupported DeepEval cache structure: {path}")
            entries = cache["test_cases_lookup_map"]
            matching = []
            for key in entries:
                case = json.loads(key)
                if not isinstance(case, dict):
                    raise ValueError(f"Unsupported DeepEval cache key: {path}")
                if _signature(case, serialize) in signatures:
                    matching.append(key)
            for key in matching:
                del entries[key]
            if matching:
                updates.append((path, cache))
                deleted_evaluations += len(matching)

        # The notebook's writer uses an atomic replacement for each file.
        for path, cache in updates:
            save_response(path, cache)
        manager.cached_test_run = None
        manager.temp_cached_test_run = None

    for path in paths:
        path.unlink()

    for name in ("all_responses", "all_failures", "evaluation_results"):
        value = namespace.get(name)
        if isinstance(value, dict):
            value.pop(agent_id, None)
    if "summary_df" in namespace:
        namespace.pop("summary_df", None)  # invalidate the derived comparison
    if isinstance(namespace.get("summary_rows"), list):
        namespace["summary_rows"][:] = [
            row for row in namespace["summary_rows"]
            if not isinstance(row, dict) or row.get("agent") != agent_id
        ]

    print(
        f"{agent_id}: {len(paths)} response files and "
        f"{deleted_evaluations} evaluation cache entries deleted."
    )
    if deleted_evaluations:
        print("Identical test cases shared with other agents are also invalidated.")


def reset_agent(agent_id: str) -> None:
    """Remove all new run caches for an agent and identifiable legacy caches.

    Call from the configured notebook only, with no active benchmark runs.
    """
    from IPython import get_ipython

    shell = get_ipython()
    if shell is None:
        raise RuntimeError("reset_agent must be called from the benchmark notebook.")
    namespace: dict[str, Any] = shell.user_ns
    required = ("AGENTS", "GOLDENS_FILE", "OUTPUT_DIR")
    missing = [name for name in required if name not in namespace]
    if missing:
        raise RuntimeError(f"Execute configuration first; missing: {', '.join(missing)}")
    spec = namespace["AGENTS"][agent_id]
    output_dir = _cache_path(namespace["OUTPUT_DIR"])
    directory = _agent_dir(agent_id, output_dir)

    # Legacy run-1 import must not resurrect answers after a reset.
    from deepeval.dataset import EvaluationDataset

    dataset = create_dataset(namespace["GOLDENS_FILE"])
    legacy_paths = [
        response_file(agent_id, spec, golden, goldens_file=namespace["GOLDENS_FILE"],
                      output_dir=output_dir, cache_epoch=namespace.get("CACHE_EPOCH", ""))
        for golden in dataset.goldens
    ]
    if any(path.exists() or path.is_symlink() for path in legacy_paths):
        from deepeval.test_run.cache import global_test_run_cache_manager
        from deepeval.utils import serialize

        _reset_agent(agent_id, namespace, dataset_factory=EvaluationDataset,
                     manager=global_test_run_cache_manager, serialize=serialize)

    if directory.exists():
        shutil.rmtree(directory)
    for name in ("all_responses", "all_failures", "evaluation_results"):
        value = namespace.get(name)
        if isinstance(value, dict):
            value.pop(agent_id, None)
    for name in ("run_df", "golden_df", "agent_df", "summary_df"):
        namespace.pop(name, None)
    print(f"{agent_id}: all run checkpoints removed.")
