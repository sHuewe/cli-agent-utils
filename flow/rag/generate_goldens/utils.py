"""Shared benchmark stages. No agent-specific SDK dependencies.

Functions take configuration explicitly; reset_agent is a Jupyter convenience
that reads the live notebook settings. Existing response keys and judge
cache semantics are unchanged.
"""
from __future__ import annotations

import asyncio
import hashlib
import importlib
import importlib.util
import inspect
import json
import os
import re
import sys
import tempfile
from collections import defaultdict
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


def create_judge(provider, model, base_url=None):
    """Construct the independent DeepEval judge."""
    from deepeval.models import OpenAIModel, OpenRouterModel, OllamaModel

    if provider == "openrouter":
        if base_url:
            raise ValueError("OpenRouter uses its fixed endpoint")
        judge = OpenRouterModel(model=model, api_key=os.environ["OPENROUTER_API_KEY"])
    elif provider == "openai":
        judge = OpenAIModel(
            model=model, api_key=os.environ["OPENAI_API_KEY"],
            **({"base_url": base_url} if base_url else {}),
        )
    elif provider == "ollama":
        judge = OllamaModel(
            model=model,
            **({"base_url": base_url} if base_url else {}),
        )
    else:
        raise ValueError(f"Unsupported judge provider: {provider}")
    return judge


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
    if not isinstance(answer, str) or not answer.strip():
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
    return output_dir / "responses" / f"{key}.json"


def read_cached_response(path):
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


async def ask_agents(
    dataset, agents, *, goldens_file, output_dir, notebook_dir=None,
    timeout_seconds=600, fresh_responses=False, cache_epoch="",
):
    """Generate or reuse normalized responses; return (responses, failures)."""
    validate_agents(agents)
    output_dir = Path(output_dir)
    notebook_dir = Path(notebook_dir) if notebook_dir is not None else Path(__file__).resolve().parent
    all_responses = {}
    all_failures = {}
    for agent_id, spec in agents.items():
        responses, failures = {}, {}
        wrapper = None
        try:
            for golden in dataset.goldens:
                golden_id = golden.additional_metadata["golden_id"]
                checkpoint = response_file(agent_id, spec, golden, goldens_file=goldens_file,
                                           output_dir=output_dir, cache_epoch=cache_epoch)
                cached = None if fresh_responses else read_cached_response(checkpoint)
                if cached is not None:
                    responses[golden_id] = cached
                    continue
                try:
                    if wrapper is None:
                        wrapper = create_wrapper(spec, notebook_dir=notebook_dir)
                        started = wrapper.start()
                        if not inspect.isawaitable(started):
                            raise TypeError("AgentWrapper.start must be async")
                        await asyncio.wait_for(started, timeout=timeout_seconds)
                    response = await invoke_agent(wrapper, golden.input, timeout_seconds=timeout_seconds)
                    save_response(checkpoint, response)
                    responses[golden_id] = response
                except Exception as error:
                    # A failed request may leave model/tool state unusable.
                    # Discard the wrapper and create a fresh one for next case.
                    failures[golden_id] = type(error).__name__
                    await close_wrapper(wrapper, timeout_seconds=timeout_seconds)
                    wrapper = None
        finally:
            await close_wrapper(wrapper, timeout_seconds=timeout_seconds)
            all_responses[agent_id] = responses
            all_failures[agent_id] = failures
        print(f"{agent_id}: {len(responses)}/{len(dataset.goldens)} answered; "
              f"{len(failures)} failed")
        if failures:
            print("  Failed Golden IDs:", ", ".join(sorted(failures)))
    return all_responses, all_failures


def evaluate_agents(
    dataset, agents, all_responses, *, judge, output_dir, threshold=0.7,
    judge_max_concurrent=4, fresh_evaluation=False, tool_compare_arguments=False,
):
    """Evaluate responses with the shared DeepEval metrics and cache."""
    from deepeval import evaluate
    from deepeval.metrics import (
        GEval, AnswerRelevancyMetric, FaithfulnessMetric,
        ContextualRecallMetric, ContextualPrecisionMetric, ToolCorrectnessMetric,
    )
    from deepeval.test_case import LLMTestCase, SingleTurnParams, ToolCall, ToolCallParams
    from deepeval.evaluate import AsyncConfig, CacheConfig, DisplayConfig

    output_dir = Path(output_dir)
    evaluation_options = {
        "cache_config": CacheConfig(use_cache=not fresh_evaluation, write_cache=True),
        "display_config": DisplayConfig(
            results_folder=str(output_dir / "deepeval"),
            inspect_after_run=False,
        ),
    }

    evaluation_results = {}
    for agent_id, spec in agents.items():
        responses = all_responses[agent_id]
        answer_cases, retrieval_cases, tool_cases = [], [], []
        for golden in dataset.goldens:
            response = responses.get(golden.additional_metadata["golden_id"])
            if response is None:
                continue  # failures are counted separately in the summary
            base = {
                "input": golden.input,
                "expected_output": golden.expected_output,
                "actual_output": response["actual_output"],
            }
            answer_cases.append(LLMTestCase(**base))
            if response["retrieval_context"]:
                retrieval_cases.append(LLMTestCase(
                    **base, retrieval_context=response["retrieval_context"],
                ))
            # Tool correctness needs a known expected tool set. Never infer one
            # from the answer or from another team's implementation.
            if response["tools_called"] is not None and golden.expected_tools is not None:
                tool_cases.append(LLMTestCase(
                    **base,
                    tools_called=[
                        ToolCall(
                            name=call["name"],
                            **({"input_parameters": call["input_parameters"]}
                               if "input_parameters" in call else {}),
                        ) for call in response["tools_called"]
                    ],
                    expected_tools=golden.expected_tools,
                ))

        correctness = GEval(
            name="Answer correctness",
            criteria=(
                "Judge factual correctness and completeness against the fixed reference. "
                "Accept paraphrases, short or detailed answers equally when all "
                "necessary facts and caveats are preserved. Penalize invented facts."
            ),
            evaluation_params=[
                SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT,
                SingleTurnParams.EXPECTED_OUTPUT,
            ],
            model=judge, threshold=threshold,
        )
        metrics = [
            correctness,
            AnswerRelevancyMetric(model=judge, threshold=threshold),
        ]
        if spec.get("style_criteria"):
            metrics.append(GEval(
                name="Style compliance",
                criteria=(
                    "Score only response style, not factual correctness. Goal: "
                    + spec["style_criteria"]
                ),
                evaluation_params=[
                    SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT,
                ],
                model=judge, threshold=threshold,
            ))

        answer_results = evaluate(
            test_cases=answer_cases, metrics=metrics,
            identifier=f"rag-{agent_id}-answer",
            async_config=AsyncConfig(max_concurrent=judge_max_concurrent),
            **evaluation_options,
        ) if answer_cases else None

        retrieval_results = None
        if retrieval_cases:
            uncertainty = GEval(
                name="Uncertainty calibration",
                criteria=(
                    "Using the actual retrieved passages, assess justified "
                    "confidence or limitations in the answer. Penalize unsupported "
                    "claims and unnecessary refusal when retrieved evidence supports "
                    "an answer. The reference is the factual target, NOT proof that "
                    "the agent retrieved it."
                ),
                evaluation_params=[
                    SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT,
                    SingleTurnParams.EXPECTED_OUTPUT, SingleTurnParams.RETRIEVAL_CONTEXT,
                ],
                model=judge, threshold=threshold,
            )
            retrieval_results = evaluate(
                test_cases=retrieval_cases,
                metrics=[
                    FaithfulnessMetric(model=judge, threshold=threshold),
                    ContextualRecallMetric(model=judge, threshold=threshold),
                    ContextualPrecisionMetric(model=judge, threshold=threshold),
                    uncertainty,
                ],
                identifier=f"rag-{agent_id}-retrieval",
                async_config=AsyncConfig(max_concurrent=judge_max_concurrent),
                **evaluation_options,
            )
        tool_results = None
        if tool_cases:
            tool_results = evaluate(
                test_cases=tool_cases,
                metrics=[
                    ToolCorrectnessMetric(
                        model=judge, threshold=threshold,
                        evaluation_params=(
                            [ToolCallParams.INPUT_PARAMETERS]
                            if tool_compare_arguments else []
                        ),
                    ),
                ],
                identifier=f"rag-{agent_id}-tools",
                async_config=AsyncConfig(max_concurrent=judge_max_concurrent),
                **evaluation_options,
            )
        evaluation_results[agent_id] = {
            "answer": answer_results,
            "retrieval": retrieval_results,
            "tools": tool_results,
            "successful_cases": len(answer_cases),
            "retrieval_cases": len(retrieval_cases),
            "tool_cases": len(tool_cases),
        }
    return evaluation_results


def summarize_results(dataset, all_responses, all_failures, evaluation_results):
    """Return a DataFrame with the existing comparison metrics and counts."""
    import pandas as pd

    summary_rows = []
    for agent_id, results in evaluation_results.items():
        scores = defaultdict(list)
        judge_errors = defaultdict(int)
        for section in ("answer", "retrieval", "tools"):
            run = results[section]
            for testcase in (getattr(run, "test_results", []) if run else []):
                for metric in testcase.metrics_data or []:
                    name = metric.name.removesuffix(" [GEval]")
                    if metric.error or metric.score is None:
                        judge_errors[name] += 1
                    else:
                        scores[name].append(float(metric.score))
        row = {
            "agent": agent_id,
            "goldens": len(dataset.goldens),
            "answered": results["successful_cases"],
            "agent_failures": len(all_failures[agent_id]),
            "retrieval_cases": results["retrieval_cases"],
            "tool_correctness_cases": results["tool_cases"],
            "tool_telemetry_cases": sum(
                response["tools_called"] is not None
                for response in all_responses[agent_id].values()
            ),
            "total_tool_calls": sum(
                len(response["tools_called"] or [])
                for response in all_responses[agent_id].values()
            ),
            "tool_error_calls": sum(
                call.get("status") in {"error", "failed", "interrupted"}
                for response in all_responses[agent_id].values()
                for call in (response["tools_called"] or [])
            ),
            "tool_calls_with_arguments": sum(
                "input_parameters" in call
                for response in all_responses[agent_id].values()
                for call in (response["tools_called"] or [])
            ),
        }
        for name in (
            "Answer correctness", "Answer Relevancy",
            "Faithfulness", "Contextual Recall", "Contextual Precision",
            "Uncertainty calibration", "Style compliance",
            "Tool Correctness",
        ):
            values = scores.get(name, [])
            row[name] = round(sum(values) / len(values), 3) if values else None
            row[name + " judged"] = len(values)
            row[name + " judge_errors"] = judge_errors[name]
        summary_rows.append(row)
    return pd.DataFrame(summary_rows)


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
        output_dir=Path(namespace["OUTPUT_DIR"]),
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
    """Reset the named agent's current checkpoints and matching judge cache.

    Read the live Jupyter user namespace, so no notebook settings need to
    be duplicated in this module. Historical reports are not deleted.
    """
    from IPython import get_ipython

    shell = get_ipython()
    if shell is None:
        raise RuntimeError("reset_agent must be called from the benchmark notebook.")
    namespace: dict[str, Any] = shell.user_ns
    required = (
        "AGENTS", "GOLDENS_FILE", "OUTPUT_DIR",
    )
    missing = [name for name in required if name not in namespace]
    if missing:
        raise RuntimeError(
            "Execute the benchmark configuration cell first. "
            f"Missing: {', '.join(missing)}"
        )
    if agent_id not in namespace["AGENTS"]:
        raise KeyError(f"Unknown agent: {agent_id!r}")

    from deepeval.dataset import EvaluationDataset
    from deepeval.test_run.cache import global_test_run_cache_manager
    from deepeval.utils import serialize

    _reset_agent(
        agent_id, namespace,
        dataset_factory=EvaluationDataset,
        manager=global_test_run_cache_manager,
        serialize=serialize,
    )
