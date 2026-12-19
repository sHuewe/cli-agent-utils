# Independent multi-model security review

A reusable cli-agent 1.2.0 flow for a defensive, blind source review with
Astra alone by default or an optional independent three-model ensemble. It is
particularly suited to cli-agent's Pydantic AI migration. It does not change
the reviewed code, run its tests, execute repository scripts, enumerate live
services or constitute a security approval.

## Run

Requires cli-agent **1.2.0** with reusable flow roots, Python script steps,
JSON inputs/schema/validators, step tool policy and a local Git executable.
Use a trusted, complete local clone of each repository. The Python helper
uses only the standard library. The flow is sequential.

Keep the Flow Root (this utils checkout) separate from the review workspace.
Put the target Git clone in the workspace as `target/`, without a
workspace-root `.cli-agent/project.toml`. A separate workspace prevents
unrelated project configuration, history, skills and generated reports
from altering review input. The reviewed repository may also be the
workspace itself (`repo_path = "."`) if this isolation is maintained.
Resolve the exact commit before reviewing; the local branch/tag must exist.

PowerShell example, from a dedicated audit workspace:

```powershell
$utils = 'C:\dev\cli-agent-utils'
git clone --branch release/v1.2.0 https://github.com/sHuewe/cli-agent.git target
git -C target rev-parse HEAD
$inputs = "$utils/flow/security_review/examples/architecture.json"
python "$utils/flow/security_review/snapshot.py" --inspect $inputs
cli-agent-flow validate flow/security_review/flow.toml --flow-root $utils --workspace . --input-file $inputs
cli-agent-flow run flow/security_review/flow.toml --flow-root $utils --workspace . --input-file $inputs
```

Bash equivalent (after creating the local clone in `target/`):

```bash
utils=/path/to/cli-agent-utils
inputs="$utils/flow/security_review/examples/architecture.json"
python "$utils/flow/security_review/snapshot.py" --inspect "$inputs"
cli-agent-flow run flow/security_review/flow.toml --flow-root "$utils" --workspace . --input-file "$inputs"
```

Use a commit SHA in a copy of the input file for reproducible comparisons.
`HEAD`, local branch names and local tags are resolved to a commit on each
run; no Git history or uncommitted changes are sent to the model. The helper
does not fetch or clone; Git transport and lazy fetches are disabled.
`--inspect` prints only file names, hashes, sizes, line counts and manifest
to stdout. No LLM is called. It uses the same include rules and budget as
the flow. Inspect the complete list before authorizing a disclosure.

The supplied `config.toml` uses OpenRouter's OpenAI-compatible endpoint
with the `OPENROUTER_API_KEY` environment variable. Supply the actual key
using the normal secret management for the process; do not write it into
the flow or input file. The effective administrator policy must separately
permit the model host and credential-variable name. The flow does not
modify machine policy or weaken the default restrictions. For private or
company code use only approved endpoints/providers and set the appropriate
OpenRouter account/workspace retention and routing guardrails (e.g. ZDR).
The flow does not enforce provider-side ZDR or prevent third-party storage.
The default config disables planning, evidence, sub-runs, Vision, skills
and debug tracing; review effective settings including admin-mandated audit
and output labeling. Do not copy real credentials into source files.

## Recommended v1.2.0 review sequence

Start with `pydantic` (framework trust contracts), then `architecture`
(end-to-end product guardrails), then `filesystem` (Windows/Linux workspace
boundary). Run the corresponding example input files, using the same pinned
local commit in all three. No Flow TOML edits are required.

```powershell
foreach ($profile in @('pydantic', 'architecture', 'filesystem')) {
    $inputs = "$utils/flow/security_review/examples/$profile.json"
    python "$utils/flow/security_review/snapshot.py" --inspect $inputs
    if ($LASTEXITCODE -ne 0) { throw "Snapshot inspection failed: $profile" }
    # Review the manifest and token estimate before authorizing a paid run.
}
# Run each selected profile individually after inspection:
$inputs = "$utils/flow/security_review/examples/pydantic.json"
cli-agent-flow run flow/security_review/flow.toml --flow-root $utils --workspace . --input-file $inputs
```

All examples select only GPT-6.2 Astra. To request all three reviewers
and consolidation, pass `--input review_mode=ensemble` explicitly. The
Pydantic review is deliberately a **trust-contract inventory**, not an
upstream source audit: it identifies product-enforced checks, framework
assumptions, concrete gaps, missing evidence, negative contract tests
and precise follow-up questions for pinned upstream source/API review.
The filesystem profile has a separate platform-focused task. Neither
uses the general numerical rubric. No upstream docs or packages are
automatically fetched.

## Review profiles and inputs

Every preset includes a small allowlist of present shared architecture,
policy, config and CI documents; absent paths are ignored. These are
cli-agent-oriented presets, not generic coverage guarantees. Select
`include` explicitly for a different project. Glob matching is case-sensitive
against forward-slash Git-relative paths (Python fnmatch; `*` can match
slashes); user exclusions are applied after includes.

| Profile | Focus |
| --- | --- |
| `architecture` | All product source except nonfunctional style/image/localized-doc assets; full review rubric, with tests/lockfile excluded by default |
| `pydantic` | Framework trust contracts: actual native paths, product-enforced invariants, upstream assumptions, verification/test plan |
| `filesystem` | Protected workspace, OS MCP, Windows/POSIX boundaries, relevant tests |
| `network` | TLS, provider/MCP/A2A, credentials, network policy and contracts |
| `sandbox` | Docker executor, skills, script/runtime authorization |
| `interfaces` | CLI/API/UI/SDK/A2A, flows, workspace and frontend boundaries |
| `enterprise` | Security audit, logging, telemetry, labels, diagnostics, session state |
| `tests-dependencies` | Lockfile, dependency/security CI scripts and selected security/contract tests; no live dependency scan |

The default architecture review automatically skips tests, examples, the
lockfile and historical review reports through its positive include list.
Past review reports, follow-up notes, obvious secret filenames, agent state,
common caches, CSS/SVG and translation Markdown are additionally excluded
even if matched by a custom include. Git symlinks, gitlinks/submodules and
non-regular entries are not followed. Selected binary/LFS/invalid UTF-8
files fail rather than silently truncating. This filter is **not a secret
scanner**: trusted operators remain responsible for reviewing the selected
files, including hard-coded credentials. A subsequent targeted review with
tests is not blind to prior hardening encoded in the tests.

All root inputs are documented in the examples:
- `repo_path`: local clone root, workspace-relative; default `target`.
- `ref`: local Git reference or exact commit (default `HEAD`).
- `profile`: preset above.
- `include`: nonempty list **replaces** the preset including common docs.
- `exclude`: additional patterns, default empty.
- `max_estimated_tokens`: input budget, default 850,000; 10,000–950,000.
- `run_id`: short unique folder name, e.g. `v12-pydantic`.
- `review_mode`: `astra` (default, one model request) or `ensemble` (three independent reviews and consolidation).

For example: `--input profile=filesystem --input run_id=v12-filesystem --input-json max_estimated_tokens=300000`.
Supply the flags to override an example input file. The estimate uses
serialized JSON bytes / 3.5, includes the prompt/schema and 16k estimated
runtime overhead. It is **not** a model-specific tokenizer or a guarantee
that any provider accepts the request. Reasoning/output tokens, provider
limits and correction turns consume additional capacity. Actual source
bytes are separately bounded. If the estimate exceeds the configured
budget, the flow fails before invoking models; choose a focused profile
or narrower include list rather than silently dropping files. Keep
headroom below each model's advertised context. The historical general-review rubric is sizable by design; the specialized Pydantic and filesystem tasks are shorter.

## Execution

```mermaid
flowchart TD
    G[Local Git commit] --> S[Deterministic snapshot and manifest]
    S --> C[GPT-6.2 Astra - always]
    S -->|ensemble only| A[GPT-6.2 Sol]
    S -->|ensemble only| B[Claude Opus 5.5]
    C --> D[Validated independent JSON reports]
    A --> D
    B --> D
    D -->|ensemble only| E[Sol: compare and consolidate]
    E --> F[Markdown report]
```

For a given profile, the same trusted review task and identical Git snapshot
are provided to each selected reviewer. The snapshot helper chooses the task
from a fixed mapping in the **separate trusted Flow Root**:
`prompts/pydantic-review.md`, `prompts/filesystem-review.md`, or
`prompts/general-review.md` (original Review-2 German rubric for other
profiles). It carries this task as the top-level `review_task` field
while every entry in `files` is untrusted repository evidence.
No source file, LLM output or user-supplied path chooses the instructions.
The selected task filename and all local pipeline files enter the snapshot
identity. No upstream framework source or documentation is automatically fetched.
 Fresh cli-agent
sessions, empty tool allowlists, no workspace/MCP/data/skills tools and
no previous model reports in reviewer prompts. Model choices are explicit
static fields in `flow.toml`, because cli-agent does not let model-generated
data change model or capability settings. If using different approved
models or another OpenAI-compatible endpoint, edit a reviewed copy of
the flow/config and adjust the consolidation prompt's model names.
No hidden model calls are made by the snapshot helper. In ensemble mode, one consolidation
call receives only the completed JSON reports, not the source dump;
findings must not be reclassified as verified merely by agreement.

Architecture with default include/exclude uses the historical full
numerical rubric and independent Deployment Gate; limitations and omitted
tests/lockfile must be disclosed. Focused profiles or explicit include/
exclude overrides intentionally return no global score/category/gate.
The schema and validator enforce scope, snapshot ID and category/score
consistency, not semantic accuracy. Scores cannot establish compliance
or replace human review, dependency scans, and adversarial tests.

Output under `security-review/<run_id>/`:
- `snapshot.json`: commit, source manifest (SHA-256 per file), file contents,
  trusted review task, estimated input tokens, pipeline fingerprint and snapshot ID.
- `review-astra.json`: independent structured review with `report_markdown`, score, category, gate, confidence.
- Ensemble only: `review-sol.json`, `review-opus.json` in the same format.
- Ensemble only: `consolidated.md`: model-generated deduplicated finding list, disagreements,
  evidence gaps, release-risk considerations, and follow-up plan.

For readability in PowerShell, e.g.
`(Get-Content -Raw security-review/v12-architecture/review-astra.json | ConvertFrom-Json).report_markdown`.
The original reports remain the primary record. The consolidated report is
not an independently verified code review. AI labels are applied by the
normal cli-agent output persistence policy.

The snapshot is rebuilt on every invocation. Reusable JSON checkpoints
are accepted only if their ID matches the new snapshot (selected commit,
file hashes, scope and local pipeline file fingerprints) and the score
fields match the scope. If source or pipeline changes, use a **new run_id**
to keep the previous results; stale checkpoints fail validation. To
deliberately replace rejected checkpoints, use cli-agent-flow's
`--delete-invalid-checkpoints` option. In ensemble mode, consolidation runs again after all three checkpoints are available. The mode itself does not change the reviewer snapshot; use distinct run IDs if separate output folders are desired. These are local workflow integrity checks,
not signed evidence against a trusted operator manually modifying files.
Do not run concurrent flows in the same workspace or modify review state
during execution.

A default execution involves one potentially large paid Astra request. Ensemble mode invokes three review requests and one consolidation request, plus possible provider/runtime retries. Check
the provider context limits and pricing before running; no live request is
needed for snapshot inspection, validation or the offline tests. Treat
generated artifacts as sensitive: they contain source and security
findings. Keep them out of Git unless deliberately publishing a reviewed
report, and apply normal access/retention rules.

## Verification

Run the standard-library snapshot/validator tests from the utils root:

```bash
python -m unittest discover -s flow/security_review/tests -v
```

If cli-agent 1.2.0 is installed, the mocked flow integration test also
exercises the actual runner, single-model and ensemble selection, specialized task selection, independent model prompts, consolidation, checkpoint resume and stale checkpoint rejection. No live OpenRouter calls.
