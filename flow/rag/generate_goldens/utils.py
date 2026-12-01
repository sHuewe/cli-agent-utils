"""Utilities for benchmark.ipynb.

After executing the notebook's configuration and response-cache helper cells:

    from utils import reset_agent
    reset_agent("cli-agent")

Use only while no benchmark evaluation is running. The response checkpoint
fingerprint must still match the configuration that produced the responses.
DeepEval's content-addressed cache does not distinguish agent identities.
Identical test cases shared by agents are invalidated together.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


_SIGNATURE_FIELDS = (
    "input", "expected_output", "actual_output", "context", "retrieval_context",
)


def _signature(case, serialize):
    return serialize({field: case.get(field) for field in _SIGNATURE_FIELDS})


def _reset_agent(agent_id, namespace, *, dataset_factory, manager, serialize):
    spec = namespace["AGENTS"][agent_id]
    response_file = namespace["response_file"]
    read_response = namespace["read_cached_response"]
    save_response = namespace["save_response"]

    # Do not use the possibly sliced dataset in the notebook.
    dataset = dataset_factory()
    dataset.add_goldens_from_json_file(str(namespace["GOLDENS_FILE"]))
    paths = set()
    signatures = set()
    for golden in dataset.goldens:
        path = Path(response_file(agent_id, spec, golden))
        if path.is_symlink():
            raise ValueError(f"Refusing symlink response checkpoint: {path}")
        if not path.exists():
            continue
        response = read_response(path)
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
        "AGENTS", "GOLDENS_FILE", "response_file",
        "read_cached_response", "save_response",
    )
    missing = [name for name in required if name not in namespace]
    if missing:
        raise RuntimeError(
            "Execute the benchmark configuration and cache helper cells first. "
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
