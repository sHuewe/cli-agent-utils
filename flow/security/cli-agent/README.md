# cli-agent security review (GLM)

A repository-specific, risk-based review of the cli-agent v1.1 release candidate.
Requires cli-agent-flow from release PR [#345](https://github.com/sHuewe/cli-agent/pull/345)
(including reusable Flow Roots, typed inputs, semantic output validators and explicit AI output labels).
No additional Python packages are needed for the review helpers.

## Prepare a fresh source snapshot

Use a separate, clean **git archive** of the exact cli-agent commit, not the
working checkout, not a repository dump and not a workspace containing
credentials or company data. Keep the utils checkout separate. This avoids
untracked files and prevents the review from modifying the development tree.
The flow excludes historical security reviews and follow-up documents from
model access; current docs are available as claims to verify against source.
Do not place copies of previous reviews elsewhere in the snapshot.

PowerShell example, starting in the cli-agent checkout:

```powershell
$utils = 'C:\dev\cli-agent-utils'
$revision = (git rev-parse HEAD).Trim()
$snapshot = "C:\review\cli-agent-$($revision.Substring(0,12))"
$archive = "$snapshot.zip"
git archive --format=zip --output=$archive $revision
Expand-Archive -LiteralPath $archive -DestinationPath $snapshot
```

Choose a new empty destination for each source revision. Do not modify the
snapshot while the flow runs. The operator supplies the Git SHA; the
inventory hashes the actual selected source contents but does not attest
their Git origin. The snapshot is suitable for the approved internal LLM
only if the source/data classification permits that transfer.

## Configure the internal GLM

Use the already approved internal GLM configuration in cli-agent. For an
isolated snapshot, an optional `$snapshot/.cli-agent/project.toml` can set
the model and capabilities (use the actual approved model ID):

```toml
[model]
model = "YOUR_INTERNAL_GLM_ID"

[agent]
evidence_enabled = true
evidence_validation_enabled = true
sub_runs_enabled = false
planning_enabled = false
max_additional_knowledge_calls = 0

[skills]
enabled = false
```

This overlays the ordinary user config; configure the internal endpoint,
credentials and timeout there or in the project config as appropriate.
Ensure no external MCPs, web context, RAG/OKF, unnecessary telemetry or
other endpoints are enabled. The flow restricts model-facing tools to
built-in OS list/read/search and internal plan/evidence tools, with no
write, execution, delegation or external tools. The final synthesis has
no tools. Administrative policy still applies; tool filtering is not an
OS/network firewall and does not prevent configured server initialization.
The helper scripts are trusted host-side Flow scripts, not model tools.
No source code is executed by the review. Evidence validation is optional;
it uses additional calls to the selected model, not an independent model.
Disable it for a lower-cost exploratory run if necessary.

## Run

```powershell
$flow = 'flow/security/cli-agent/flow.toml'
cli-agent-flow validate $flow --flow-root $utils --workspace $snapshot --input "revision=$revision"
cli-agent-flow run $flow --flow-root $utils --workspace $snapshot --input "revision=$revision" --input run_id=rc1 --input model_label=internal-glm
```

`revision` is required; `run_id` defaults to `rc1` (short ASCII identifier);
`model_label` defaults to `internal-glm` and is a cache/report identifier,
**not** a model override. Supply the actual model/configuration identifier
and change it when switching model, endpoint profile or review settings.
`language` defaults to `de`; use `--input language=en` for an English final
report. The selected model must support cli-agent's tool calling and
structured JSON outputs. The run is sequential, with six independent
domain sessions and one independent cross-domain session. The cross session
rechecks every critical/high candidate and explores interactions. The final
tool-free call writes a German (default) or English report. There is no
paid external-model call or independent second model configured by this flow.

## Results and resume

All artifacts are under `security-review/<run_id>/` in the snapshot:

- `inventory.json`: selected source paths, SHA-256 hashes, actual snapshot
  digest, contract digest and deterministic review tasks (no source text).
- `domains/*.json`: source-grounded candidate findings, coverage references
  and gaps for policy/network; MCP/runtime; Skills/sandbox; filesystem/Flow;
  API/logging; CI/supply chain.
- `cross-input/*.json`: deterministic cross-review task bound to the exact
  domain reports; `cross/*.json`: new findings and recheck verdicts.
- `report.md` and its AI metadata sidecar: readable synthesis; the JSON
  results are authoritative if the synthesis omits or misstates details.

The inventory and cross-task preparation rerun without an LLM. Domain
checkpoints are keyed by the selected-source digest, flow contract and root
inputs; cross-review checkpoints additionally include a hash of the domain
reports. The final Markdown is regenerated on each successful run. Resume
with the same inputs and unchanged snapshot; change run_id for a fresh
review/configuration, or use a new snapshot for a new revision. Do not edit
checkpoints manually. Old content-addressed artifacts remain for inspection;
only current tasks are used. Copy the completed review to approved storage
before discarding the snapshot. No automatic publication or Git changes occur.

## Review quality and limits

The selected inventory covers source, tests, scripts, workflows, current
documentation, examples and explicit root project/config/build files; previous
reports, generated review state, cache/build folders and obvious non-text
assets are excluded. The initial tasks pass only bounded path hints, not a
full repository dump. The reviewers use targeted search and ranged reads.
The host-side validator checks the actual snapshot digest, domain/ID
consistency, inclusive line ranges, exact verbatim quotes, and critical/high
recheck accounting. It cannot prove a model really examined every reported
path or that the cited code establishes exploitability. Partial/blocked
reviews must disclose gaps. The prompt's read-call target is advisory, not
an enforced token cap. One large cross-review can still need substantial
context; its result schema and domain reports are bounded. The internal
model's limits and cli-agent runtime budgets still apply.

This is static, model-assisted security review of a particular source
snapshot; no tests, penetration tests, live endpoint or current advisory
queries are executed. The same-model recheck is a separate session, not
independent model validation. Have humans or another model validate material
findings against the actual code. Do not equate no findings with security
or audit approval. Since the harness is itself the subject, an independent
human audit or separate trusted review runtime remains valuable.
