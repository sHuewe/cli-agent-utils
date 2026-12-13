"""Migrate cli-agent-utils benchmark evaluation checkpoints to versionless keys.

Import this module in benchmark.ipynb and call migrate_evaluation_checkpoints
with the existing notebook settings and cached all_responses. No LLM calls.
Run without concurrent benchmark writers. Dry-run is enabled by default.
"""


def migrate_evaluation_checkpoints(
    dataset, agents, all_responses, *, old_version, judge_identity,
    goldens_file, output_dir, threshold=0.7, tool_compare_arguments=False,
    cache_epoch="", dry_run=True,
):
    import utils

    if not isinstance(old_version, str) or not old_version.strip():
        raise ValueError("old_version must be the exact previous DeepEval version")

    stats = dict(found=0, migrated=0, would_migrate=0,
                 destination_exists=0, invalid_source=0)
    goldens = {g.additional_metadata["golden_id"]: g for g in dataset.goldens}

    for agent_id, spec in agents.items():
        identity = {
            "judge": judge_identity,
            "threshold": threshold,
            "style": spec.get("style_criteria"),
            "tool_compare_arguments": tool_compare_arguments,
            "metric_schema_version": 1,
        }
        old_key = utils._digest({**identity, "deepeval_version": old_version})
        new_key = utils._digest(identity)

        for (golden_id, run_id), answer in all_responses.get(agent_id, {}).items():
            golden = goldens.get(golden_id)
            if golden is None or not utils._valid_answer(answer):
                continue
            directory = utils._run_dir(
                agent_id, spec, run_id, goldens_file=goldens_file,
                output_dir=output_dir, cache_epoch=cache_epoch,
            )
            expected_tools = (
                None if golden.expected_tools is None else
                [tool.model_dump(mode="json") for tool in golden.expected_tools]
            )
            generation_key = utils._digest([
                answer["generation_id"], answer["response"], expected_tools,
            ])
            golden_key = utils._golden_key(golden)

            for name in utils.METRIC_NAMES:
                old_paths = utils._metric_paths(
                    directory, old_key, golden_key, generation_key, name,
                )
                new_paths = utils._metric_paths(
                    directory, new_key, golden_key, generation_key, name,
                )
                # Mirror evaluate_agents: compact takes precedence, even if
                # its record is invalid. Legacy is only a fallback if absent.
                source = next((p for p in old_paths if p.exists() or p.is_symlink()), None)
                if source is None:
                    continue
                stats["found"] += 1
                record = utils._read_record(source)
                if not utils._valid_metric(record):
                    stats["invalid_source"] += 1
                    continue
                if any(p.exists() or p.is_symlink() for p in new_paths):
                    stats["destination_exists"] += 1
                    continue
                if dry_run:
                    stats["would_migrate"] += 1
                else:
                    # Keep score, reason, attempts and other source metadata.
                    # Record provenance, not as part of the destination key.
                    utils.save_response(new_paths[0], {
                        **record, "deepeval_version": old_version,
                    })
                    stats["migrated"] += 1

    return stats
