# Source knowledge pipeline (v1)

Shared, source-grounded analysis with independent OKF and human-documentation
renderers. This is separate from the legacy source flow and document-derived OKF
v4. Requires Python 3.11+, PyYAML (workspace dependency), and cli-agent-flow
with Python script steps, structured JSON checkpoints and flow/step system
prompt support (cli-agent PR #331 or later).

Copy the flow directory together with the existing flow/okf/v4 Python helpers
into the project workspace (or use the repository itself as workspace).
Configure source scope directly in `phase-a.toml`, in the inventory step's
`[steps.python_script]` table:

```toml
args = [
    "inventory",
    "--source-roots", "src",
    "--source-files", "pom.xml",
    "--exclude", "src/test/resources",
    "--include",
]
```

The example explicitly selects `pom.xml`; omit that argument value if the file
does not exist. The shipped TOML selects only `src` and no individual files.
No separate configuration file is required. Phase A persists the effective
configuration in its inventory; subsequent phases use that configuration,
not the current TOML or optional legacy JSON settings. Rerun Phase A after
changing configuration.
Default source discovery is restricted to the named `src/` input directory.
Only configured source roots and explicitly listed files are considered;
the workspace itself is never recursively scanned. The entire workspace-root
`flow/` directory, known build/cache/generated directories and obvious secret
filenames are excluded even when explicitly selected. Remove the example
`pom.xml` entry if it does not exist in your project. Review scope explicitly; this is NOT a secret
scanner. Do not send sensitive source to an unapproved model. Selected oversized files, long lines, undecodable text or unexpected
control characters fail explicitly rather than being silently truncated. Use include/exclude patterns or split inputs. Symlinks and
junctions are not traversed. Use one process per workspace.

Run from the target workspace:
```powershell
cli-agent-flow run flow/source_knowledge/phase-a.toml --workspace .
cli-agent-flow run flow/source_knowledge/phase-b.toml --workspace .
cli-agent-flow run flow/source_knowledge/phase-c.toml --workspace .
cli-agent-flow run flow/source_knowledge/okf/phase-d.toml --workspace .
cli-agent-flow run flow/source_knowledge/okf/phase-e.toml --workspace .
cli-agent-flow run flow/source_knowledge/documentation/phase-d.toml --workspace .
cli-agent-flow run flow/source_knowledge/documentation/phase-e.toml --workspace .
```
Run either or both output branches. Results: source-knowledge/okf/index.md
and source-knowledge/docs/index.md with separate functional and technical
Markdown documents. All analysis state is under source-knowledge/state.
A inventories and chunks, B independently reviews source claims, C groups
bounded batches into a shared topic registry, D creates per-format plans,
E independently reviews/repairs each section. Documentation D additionally
plans semantic chapters across extraction categories and a global reading order
with a project overview. E reuses the outline and publishes Python-generated
navigation and source references. LLMs have no workspace or tool access. Stable task keys
bind prompts, schema, source content, module context and prior responses.
No model writes Markdown, YAML, IDs or output paths.

## Updates

Repeat A–C after code changes, then D–E for the desired outputs. Unchanged
tasks retain content-addressed checkpoints; source deletions drop their claims.
Module mode invalidates changed files and other chunks in the same path-based
module; root build/config changes invalidate all modules. This is a conservative
heuristic within modules, not a complete cross-language dependency graph.
For changes with uncertain cross-module effects use dependency_mode=global,
which invalidates all extraction tasks on any selected source change.
Stable topic IDs are derived from normalized labels; exact labels consolidate
across batches, but semantic synonym reconciliation is not yet global.
Section drafts are invalidated only by their relevant knowledge, output mode,
language, title or implementation/prompt/schema changes. Existing output with
the same manifest is left untouched; changes to managed files or unknown files
in a publication directory fail rather than overwrite manual work. Back up or
move such a directory before regenerating. Importing arbitrary existing docs
or OKFs is intentionally deferred. Old checkpoints are not automatically
garbage collected. Independent review improves coverage but cannot guarantee
every semantic claim; source ranges are validated deterministically.

## System prompts

All model-containing phases (B, C, both E variants and the documentation outline subflow) explicitly replace the
configurable base system prompt with `system/base.md`. Individual LLM steps
append their specialized role from the same directory. The OKF and documentation
writers and reviewers have separate roles. Deterministic A, OKF D, the canonical documentation D plan and Python
steps do not set model-specific prompts. Paths are workspace-relative. The
runtime's own MCP, permission, time and structured-output rules are unchanged.
The task prompts and schemas remain unchanged, and the system prompt files are
intentionally NOT included in content-addressed checkpoint keys. Editing only
these system prompts does not invalidate existing checkpoints. To rerun an
affected model step, explicitly remove its relevant checkpoints (downstream
keys already depend on changed results). Never edit generated state while a
flow is running.

## Functional and technical perspectives

Every extracted and independently reviewed Knowledge Item has a required
`audience`: `user`, `developer` or `both`, independent of its existing category.
User-facing facts cover behavior, workflows, dependencies, configuration,
interfaces and operations. Developer facts cover evidenced code architecture,
modules and responsibilities, concrete symbols, internal interfaces, data and
control flow, implementation dependencies and extension points. Shared facts
are stored once and placed in the functional view. Topic grouping partitions
by view as well as category; related topics preferentially link across views
when they have source overlap or matching titles. No semantic link completeness
is guaranteed. A view with no supported facts is not filled with invented text.

OKF publishes user/shared topics under the existing category folders and
developer topics under `technical/<category>/`, with recursive navigation and
relative cross-view links. Human-documentation Phase E now publishes up to
two separate documents, `functional-documentation.md` and
`technical-documentation.md`, linked from `index.md` with a project abstract.
Only views with supported facts are emitted. Each standalone document begins
with the same 3–5 sentence evidence-grounded project introduction as the
index, explaining what the software does and its practical purpose. A separate
view-specific overview follows, then a compact table of contents listing semantic chapters
with descriptions, and topic subsections. Category is a hint, not a chapter
boundary. The global outline uses bounded topic summaries (24 topics per
call), up to two hierarchical reduction levels (12 summaries per call), and
one ordered chapter catalog per audience. The catalog is fixed before topics
are assigned in independent batches. All batches see the same catalog; each
topic must be assigned exactly once. Empty chapters are omitted. Descriptions
are generated from representative assigned topics, and the final abstract
sees compact descriptions of every nonempty chapter. The catalog's reading
order is preserved. No per-chapter topic count limit applies to the global
assignment.
The root index
links directly to chapters in both views. Existing reviewed section bodies,
IDs and source references are preserved; relative cross-document links are
recalculated. Overviews and chapter descriptions are based on samples of
verified Knowledge Items, not invented facts.

For an already completed documentation run, update the flow files and run
only the standalone publication continuation:

```powershell
cli-agent-flow run flow/source_knowledge/documentation/republish.toml --workspace .
```

No deletion of Phase A–D or draft/review checkpoints is required. The canonical
D plan and section review task identities remain unchanged, even if the
stored `document_layout` is `single`. The new structured publisher always
splits views at publication time. The old Python `publish` action still
supports the configured single/multi layouts for legacy callers. New versioned outline decisions (including global ordering) are in `state/docs/chapters/` and
`state/docs/abstract-parts/` and `state/docs/abstracts/`. Upgrading from the
previous global abstract reuses chapter, draft and review checkpoints and
creates the new bounded abstract checkpoints. Existing untouched managed output is atomically
replaced; manual edits remain protected.

The audience field changes the extraction/review data contract and the
knowledge, topic and plan registry versions. Existing pre-audience states
must be refreshed by rerunning A–C and D–E for the desired outputs. The
existing content-addressed mechanism selects new checkpoint keys because
the schema, Python implementation and task prompts changed; no new system
prompt invalidation behavior is introduced. Existing untouched managed
publications are replaced normally; manually modified output remains protected.

## Source encodings

Source discovery decodes BOM-marked UTF-8/16/32, otherwise strict UTF-8,
Windows-1252 and finally ISO-8859-1. Legacy Java properties files therefore
need not be excluded. These single-byte encodings are ambiguous; automatic
selection is a heuristic, not proof of the original encoding. Explicit rules
in source-knowledge.json override the automatic fallback, for example:

```json
{"encodings": {"*.properties": "ISO-8859-1"}}
```

Rules use workspace-relative fnmatch patterns. Conflicting rules or BOMs
fail explicitly. Supported codecs are UTF-8, UTF-16/32 (including explicit
endianness), Windows-1252 and ISO-8859-1. No replacement-character decoding
is used. NUL and unexpected control characters are rejected unless a strict JSON
parse establishes valid JSON string contents (such as DEL/C1 characters).
For JSON only, BOM-less UTF-16/32 is also recognized when a complete parse
succeeds and no explicit encoding rule is configured. This is not a universal
binary detector. Rejected control characters are reported with the selected
encoding and first offending Unicode code point. Original bytes are never changed. The inventory
records the selected codec, hashes original bytes and writes UTF-8 analysis
chunks with physical CR/LF line numbers. Encoding choices also enter module
dependency fingerprints. Rerun Phase A after upgrading from inventory v1;
existing downstream keys change with the implementation and inventory format.


## Selecting source scope

Use the inventory step's static Python arguments in Phase A. For example,
to analyze Java source directories and exclude test data:

```toml
args = ["inventory", "--source-roots", "src", "--source-files", "--exclude", "src/test/resources", "--include"]
```

The default is `source_roots: ["src"]` and `source_files: []`. If `src` does
not exist, configure the actual source directories; there is no fallback to
scanning the workspace. Multiple named source roots are supported. Add
individual files, such as top-level build configuration and README files,
using `--source-files` (each named file must exist), for example:

```toml
args = ["inventory", "--source-roots", "backend/src", "frontend/src", "--source-files", "pom.xml", "README.md", "--exclude", "--include"]
```

For projects with only top-level source files, specify `--source-roots` without values and
list those files explicitly. All paths are workspace-relative, exact names;
`.` and traversal/absolute paths are rejected. The workspace-root `flow/`
subtree is reserved for copied pipeline infrastructure and cannot be selected
as either a root or a file. Include/exclude patterns refine the selected inputs,
not the entire workspace. Explicit files must also satisfy the file filters.
An exact excluded directory prunes its entire subtree; glob patterns
are also supported. Agent state (`.cli-agent`), common dependency/cache
directories and build outputs such as `target`, `build`, `dist` and
`.gradle` are always excluded at any nesting depth, even with include
patterns or explicit source roots.

The TOML `exclude_paths` setting governs the flow runner's agent access.
It is not forwarded to the Python script by the current runner's stdin
envelope. Inventory scope is therefore configured separately here; do not
assume a TOML-only exclusion prevents inventory from reading a source.
Keep both settings aligned if you use additional security exclusions.
After changing source scope or upgrading from older inventory versions, rerun Phase A,
then the remaining phases. Old `source_roots: ["."]` configurations must be
replaced with named directories and/or explicit files.

### Chunk sizing for extraction timeouts

For dense source or models that time out on individual extraction requests,
add the following optional arguments to the Phase A `args` list:

```toml
    "--max-chunk-chars", "5000",
    "--max-chunk-lines", "90",
```

Defaults remain 10,000 characters and 180 lines; supported integer ranges
are 1–10,000 and 1–180 respectively. The character budget uses the existing
source length plus an estimated 10 characters per line for numbering.
A physical source line longer than the selected character limit fails
explicitly; raise the limit or split/exclude that line/file. Source line
numbers are never truncated or renumbered. Smaller chunks increase the
number of calls, but reduce extraction and review context per call.

Rerun Phase A, then B–C and the desired D–E branch. The effective limits
are persisted in inventory v4 and used by later phases, not read from the
current TOML. Old v4 inventories without the new fields use the original
defaults. Task keys depend on actual chunk boundaries/content and source
fingerprints, not the configured limits themselves: unchanged chunks and
existing review checkpoints remain reusable. No checkpoint deletion is
required. Legacy JSON config also accepts `max_chunk_chars` and
`max_chunk_lines`; explicit Phase A arguments take precedence.

### Legacy chapter sizing (old outline actions only)

For legacy callers of the old outline actions, add optional arguments to the Phase A `args` list (these affect only
documentation chapter planning, not source extraction or section generation):

```toml
    "--chapter-batch-size", "12",
    "--chapter-max-topics", "12",
    "--chapter-min-topics", "3",
    "--chapter-evidence-samples", "2",
    "--chapter-evidence-chars", "160",
```

Defaults are 24, 16, 3, 2 and 240 respectively. Batch size, max topics,
sample count and sample length may be reduced down to 1; min topics
must be between 1 and the configured max topics. The batch is additionally
capped at three times max topics (the response schema permits three
chapters). For small or uneven batches, the preferred minimum is reduced
if necessary to make a complete partition possible.

Rerun Phase A with the original source scope and chunk settings, then rerun
`documentation/republish.toml` if section drafts and reviews already exist;
otherwise resume Phase D/E as appropriate. Chapter settings are persisted in
the inventory and shared across chapter planning, abstract tasks and
publication. Changing only these settings does not change the source
fingerprint, extraction/review keys, topic registry or canonical section plan.
Only changed outline tasks need new decisions. Existing inventories without
these settings use the defaults. The legacy JSON config also accepts the
corresponding underscore names.

Additional Phase A arguments: `--module-depth`, `--dependency-mode`,
`--language`, `--document-layout` and `--encodings` (a JSON object string).
Optional legacy `source-knowledge.json` settings remain supported for options
not supplied as script arguments. Explicit arguments take precedence; a list
option with no values clears the corresponding legacy list. The shipped TOML
explicitly sets all four scope lists. All effective settings are persisted in
inventory v4, including language and document layout. Changing legacy settings
or Phase A arguments has no effect on later phases until Phase A is rerun.

## Recovering source review failures

Phase B forwards invalid extraction proposals to the independent reviewer with
explicit deterministic validation diagnostics. A proposal is never accepted as
verified knowledge. Reviews with unresolved status, invalid structure or bad
source ranges are retried in up to two targeted rounds. Valid review checkpoints
are retained. Each retry has its own content-addressed key and output directory,
and is bound to the previous failed response and its diagnostics. Collection
accepts only strictly validated successful reviews, and reports all remaining
failed chunks and exact checkpoint paths if retries are exhausted. No source
ranges are automatically shifted or clamped. For a further manual retry, inspect
and move aside only the identified last-round checkpoint, then rerun Phase B.

Implementation revisions are now stage-specific; maintainers must bump the
relevant entries in STAGE_REVISIONS when changing deterministic semantics,
including shared helper changes. Task prompt/schema fingerprints remain part of the keys. The extraction revision initially preserves the previous v4
implementation hash (LF and known CRLF checkout variant) so that an unchanged
inventory and extraction checkpoints from the preceding release are reusable.
For that upgrade, rerun Phase B directly; Phase A is not needed if the existing
inventory validates. Earlier or locally modified implementation versions, or
changed extraction prompt/schema bytes, may require a new Phase A. New review
keys are expected for this review-contract change. No automatic deletion of
checkpoints is performed.

## Model input scope and direct context

All model steps run with `workspace_access = "none"` and
`allowed_tools = []`. Python deterministically loads the exact assigned
inputs when preparing execution tasks (`--inline-context`). The existing
foreach variable supplies these values as structured JSON in `task.context`,
so no model calls to os__read_file are needed.

| Step | Context fields |
| --- | --- |
| B extract | chunk (numbered source text) |
| B review / targeted retry | chunk, proposal, previous_review (retry only, if available) |
| C group | payload |
| E write (both modes) | payload |
| E review (both modes) | payload, draft |

The task metadata is authoritative for scope. The inline context is untrusted
reference data, not instructions. Source paths and evidence references are
attribution metadata. Only the assigned data is supplied to each iteration.
Evidence ranges still use the printed absolute source line labels.

Execution-facing task lists now contain inline data and may be larger on
disk; the runner's existing structured-output limits still apply. Canonical
task generation, inventory fingerprints and deterministic collection are
unchanged. Exact known transport-only prompt substitutions preserve prior
checkpoint fingerprints; other prompt edits still change them. System-prompt
changes do not invalidate checkpoints. Resume by rerunning the affected
phase; existing valid model outputs are reused. The new flow files, prompts
and Python helper must be updated together. No cli-agent update is required.


### Task-local output validation

Requires a cli-agent version supporting `[steps.output_validator]`.
Every JSON model step in the main flows now uses a trusted read-only Python
validator with two correction attempts. It shares the deterministic proposal
checks with the apply/publish scripts. Existing JSON checkpoint paths and task
keys are unchanged; to regenerate only rejected checkpoints, run the affected
phase with `--delete-invalid-checkpoints` (alias
`--delete-invalide-checkpoints`). A validator crash is not a rejected result.
Final cross-task, source integrity and publication checks still run.
Phase B's explicit unresolved extraction review remains a valid finding for its existing targeted review rounds. Phase E requires a publishable section/review; unresolved reviews cannot be published.


### Global outline configuration (current documentation flow)

Create the optional file `flow/source_knowledge/documentation/config.toml`:

```toml
[chapters]
batch_size = 12
evidence_samples = 1
evidence_chars = 120
max_chapters = 12
```

These are the defaults. Ranges: batch_size 1–24, evidence_samples 1–2,
evidence_chars 1–240, max_chapters 1–16 per audience. Settings are read
directly by all global outline actions. Changing only assignment batch
size or evidence does not invalidate the global design checkpoints.
No Phase A rerun is necessary. Phase A chapter options are retained for
legacy outline actions, not used by the new global flow. Existing
section plans, drafts and reviews remain compatible. The new checkpoint
namespace is `state/docs/global/`. On the first republish after upgrading,
global outline decisions are generated once; old local outlines are not
used. Two reduction levels support up to 41,472 topics per audience;
larger projects fail explicitly instead of silently sampling the global
design input. Summaries necessarily compress detail; chapter descriptions
use up to 12 representative assigned topics, while every topic is published.
