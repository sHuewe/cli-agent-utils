# Source knowledge pipeline (v1)

Shared, source-grounded analysis with independent OKF and human-documentation
renderers. This is separate from the legacy source flow and document-derived OKF
v4. Requires Python 3.11+, PyYAML (workspace dependency), and cli-agent-flow
with Python script steps, structured JSON checkpoints and flow/step system
prompt support (cli-agent PR #331 or later).

Copy the flow directory together with the existing flow/okf/v4 Python helpers
into the project workspace (or use the repository itself as workspace).
Optional workspace-root source-knowledge.json:
```json
{
  "source_roots": ["."],
  "include": [],
  "exclude": ["**/generated/**", "vendor/**"],
  "module_depth": 2,
  "dependency_mode": "module",
  "language": "en",
  "document_layout": "single"
}
```
Default source discovery includes common source, build, config and Markdown
files, excludes known build/cache/generated directories, the pipeline itself
(`flow/source_knowledge`) and its required `flow/okf/v4` helpers, and obvious
secret filenames. Both infrastructure exclusions also apply when using include
patterns or explicitly selecting a source root. Review scope explicitly; this is NOT a secret
scanner. Do not send sensitive source to an unapproved model. Selected
non-UTF-8, oversized files or long lines fail explicitly rather than being
silently truncated. Use include/exclude patterns or split inputs. Symlinks and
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
and source-knowledge/docs/documentation.md (multi layout: category documents
linked from index.md). All analysis state is under source-knowledge/state.
A inventories and chunks, B independently reviews source claims, C groups
bounded batches into a shared topic registry, D creates per-format plans,
E independently reviews/repairs each section and publishes Python-generated
navigation and source references. LLMs have read-only access. Stable task keys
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

All model-containing phases (B, C and both E variants) explicitly replace the
configurable base system prompt with `system/base.md`. Individual LLM steps
append their specialized role from the same directory. The OKF and documentation
writers and reviewers have separate roles. Deterministic A/D phases and Python
steps do not set model-specific prompts. Paths are workspace-relative. The
runtime's own MCP, permission, time and structured-output rules are unchanged.
The task prompts and schemas remain unchanged, and the system prompt files are
intentionally NOT included in content-addressed checkpoint keys. Editing only
these system prompts does not invalidate existing checkpoints. To rerun an
affected model step, explicitly remove its relevant checkpoints (downstream
keys already depend on changed results). Never edit generated state while a
flow is running.
