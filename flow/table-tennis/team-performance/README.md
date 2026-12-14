# Team performance analysis

A private, repeatable offline analysis of completed rated singles, with one
native sandbox execution per player, a deterministic direct pairwise comparison
and one LLM report. No real player or club data belongs in this repository.

## Setup

Requires cli-agent with native skill-script Flow steps and context collections,
the installed table-tennis skill, and an administrator-approved Python sandbox.
Copy this entire directory to a **separate private workspace**; run the flow from
that workspace (skill installation roots must be disjoint). Keep data and
generated reports out of Git. The model is used only for the final interpretation.

Add to the workspace's private .cli-agent/project.toml (or the user config):

```toml
[skills.context_files.table-tennis.current_ratings]
path = "ratings/current.csv"
mode = "resource"
description = "Current ratings, keyed by player_id"

[skills.context_collections.table-tennis.histories]
directory = "matches/season"
extensions = [".csv"]
description = "One CSV per player's historical rated singles"
```

Files resolve under .cli-agent/context in the workspace, then the application's
context directory. The histories directory is nonrecursive. Use opaque IDs,
e.g. player-001.csv, and exactly the same ID in ratings/current.csv.

History format (UTF-8, comma-separated, no real names in the examples):

```csv
Datum,Mannschaft,Spieler,TTR_Gegner,Ergebnis,TTR_INITIAL
2026-10-01,league-opponent-001,opponent-001,1250,3:1,1200
2026-10-01,league-opponent-001,opponent-002,1190,1:3,1200
```

Mannschaft and Spieler are optional; the remaining columns are required.
When Mannschaft is included, a blank value means non-league. Histories must
contain only rated singles; exclude doubles and unrated walkovers. Use
pre-event ratings, no Q-TTR substitutions. Filenames must be unique ASCII
player IDs (letters, digits, hyphens, underscores, up to 64 characters).
Use all recorded events from the same intended season for each player.

Current ratings file:

```csv
player_id,ttr,date
player-001,1203,2026-10-02
```

### Convert a full player history HTML page

Select the intended season in the TTR history page, expand **all** encounters
so the individual results and opponent ratings are present, and copy the
complete rendered HTML document (including the TTR chart). A table fragment
or a collapsed page is not sufficient. The converter reads the single
player's chart metadata for their numeric ID and club, and the event TTR
column for TTR_INITIAL (pre-event rating).

```sh
python -m pip install pandas beautifulsoup4
python ../scripts/html_to_csv.py history.html .cli-agent/context/matches/season
```

The second argument is an output directory, created if necessary. The output
filename is automatically derived from the chart's NU-prefixed player ID,
e.g. 101.csv. Rerunning replaces that player's CSV. Multiple chart series,
missing details, inconsistent event balances, ambiguous club matches and
invalid ratings fail instead of generating partial data. No network access
is required. Histories containing events for former clubs may need separate
preparation; the converter uses the current profile club.

### Convert a saved player ranking HTML table

The sibling script `../scripts/ttr_html_to_csv.py` extracts ratings from
the saved andro ranking table (or a full HTML page containing exactly one
matching table). Like the match-history converter it requires pandas and
beautifulsoup4.

```sh
python -m pip install pandas beautifulsoup4
python ../scripts/ttr_html_to_csv.py ranking.html current.csv --date 2026-10-02
```

Pass the actual rating snapshot date; the HTML does not encode it.
The converter uses the numeric suffix of each player's
`click-tt-player-popup.trigger.<id>` attribute as player_id, independent of
rank or profile URL type. The full-page match-history converter automatically uses this same numeric
ID as its filename, e.g. `101.csv`.
The optional player_name and club columns are propagated through the individual
and team analysis and shown in the report. IDs remain the sole join keys.
If names are absent, reports fall back to IDs. Names and clubs of selected
players are included in the final model context; use IDs-only input if this
is not desired. Keep the generated CSV private
and place it at the configured ratings/current.csv path. No network
requests are made. Missing/invalid TTRs or IDs and duplicate IDs are
rejected rather than silently omitted.

The current rating is an explicit reference, not inferred from the last
pre-event value. Optional fixed-K chain checks can be enabled by adding
"--k", "16" to player-analysis args only when that assumption is appropriate.
Maximum 32 players, 200 singles per player; the skill rejects invalid input.

## Run

```sh
cli-agent-flow validate flow.toml
cli-agent-flow run flow.toml
```

The inventory is refreshed on each run. Each individual checkpoint path
includes a fingerprint of that history, the shared ratings CSV, installed
skill code, runtime policy and native script declarations in the flow.
Unchanged individuals can resume; changing a history creates a new output
only for that player, changing the shared ratings file invalidates all.
Old content-addressed checkpoints are retained; remove obsolete results
manually when no longer needed. Team comparison and report always refresh.

Outputs: results/inventory.json (metadata only), results/players/*.json,
results/comparison.json, results/tables.md (deterministic),
results/interpretation.md (LLM narrative) and results/report.md (assembled). The deterministic pairwise
comparison uses exact conditional logistic win-count tests and Holm
correction; pointwise intervals are not simultaneous. The data may not
support a statistically identifiable ordering. Official team registration
rules are separate. A missing or invalid data file stops the relevant step.
The sandbox operates offline by default even if the installed skill has
a network grant. The interpretation step activates the table-tennis skill and explicitly
preloads references/performance.md using steps.skill_resources. The empty
tool allowlist disables all tools, while the skill and the selected reference
provide the interpretation methodology. The prompt specifies only the
requested report, not a duplicate statistical method. Requires Core support
for explicit skill-resource preloading and text output from native skill
scripts (cli-agent PR #336). The deterministic report command creates all
numeric Markdown tables, and the final sandbox step appends the interpretation
without rewriting them. The interpretation uses `ai_label_position = "start"`
(requires core support for label positioning), and the assembled report starts
with a visible disclosure distinguishing AI-generated interpretation from
computed statistics. The configured model remains in the interpretation's
AI metadata; the deterministic assembly does not invent a model identity.
No statistical trend test is added.
