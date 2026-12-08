# Context data contract

The installed script never searches the user's context directory itself.
The Core resolves registered files and passes only explicitly selected
inputs into the sandbox. This document defines the canonical interoperable
CSV formats for this skill and the existing Python readers.

## Context resource vs installed skill resource

- Installed skill resources (references/*.md etc.) are relative to the
  installed skill root and read through agent__read_skill_resource(skill,path).
  They describe the method and tool syntax, not the user's private datasets.
- Registered context files are user/project data. Inline mode injects the
  contents; resource mode injects metadata and provides on-demand access
  through agent__read_skill_context(skill,name). Collections expose individual
  resource names such as collection/player-001.csv, not a directory input.
- Both inline and resource context files support direct context_file inputs
  to installed skill scripts. A label is not an OS path. Skill references
  and generated sandbox artifacts are separate namespaces.
- See config.example.toml for own/opponent registration examples. Prefer
  compact inline rating snapshots and on-demand history collections.
  Keep real player data in the private context directory, outside the skill.

## Common CSV requirements

UTF-8 (optional BOM), comma separator, header row with unique exact
case-sensitive names, at least one data row, consistent number of columns.
The readers accept extra columns but ignore them unless explicitly described
below. No automatic aliases or case conversion. Maximum 128,000 bytes per
CSV; maximum 512 rating rows and 200 singles per history. Unknown or invalid
required values fail rather than being silently invented.

## Current ratings CSV

Canonical full header:

```csv
player_id,ttr,date,player_name,club
player-001,1203,2026-10-04,Example Player,Example Club
```

| Field | Required by parser | Meaning |
|---|---|---|
| player_id | yes | Unique exact string key, 1..64 ASCII characters; starts with a letter/digit, then letters/digits/_/-. Case-insensitive duplicates rejected; joins are case-sensitive. Preserve numeric IDs as strings. |
| ttr | yes | Actual current/daily TTR snapshot, integer 0..4000, not Q-TTR or fitted performance. |
| date | yes | Snapshot date, ISO YYYY-MM-DD. For player-analysis must be on or after the last recorded match. |
| player_name | no, recommended | Display name of the rating owner; enables human-readable reports. |
| club | no, recommended | Display club of the rating owner; not a team/lineup identifier. |

Other players in a ranking file are allowed; only the selected exact
player_id is used for individual analysis. A published Q-TTR is a different
rating type; do not silently store it as actual current TTR. For a known
approximate reference, pass explicit --reference-ttr with appropriate
rating-kind and disclose its provenance instead of presenting it as
current. When no suitable reference exists, omit both reference options.

## Rated singles CSV

Canonical full header (one player's history per file):

```csv
Datum,Mannschaft,Spieler,TTR_Gegner,Ergebnis,TTR_INITIAL
2026-10-01,Example Opponent II,Opponent A,1250,3:1,1200
2026-10-01,Example Opponent II,Opponent B,1190,1:3,1200
```

| Field | Required by parser | Meaning |
|---|---|---|
| Datum | yes | Date of the rated event, ISO YYYY-MM-DD. |
| Mannschaft | no, recommended | Opposing team; blank means non-league (e.g. tournament). If absent, league classification is unknown. Does not encode the owner's team, position or competition ID. |
| Spieler | no, recommended | Opponent display name, never the history owner. Not a join key and not used for statistical calculation. |
| TTR_Gegner | yes | Opponent's pre-event TTR, integer 0..4000. |
| Ergebnis | yes | Completed best-of-five score from history owner's perspective: 3:0,3:1,3:2,0:3,1:3,2:3. |
| TTR_INITIAL | yes | History owner's pre-event TTR, integer 0..4000. All rated singles of the same event use that event's initial rating. |

Use one rated singles per row, exclude doubles and unrated walkovers.
Preserve actual order within one day; the reader stably sorts by date.
A file may span multiple teams and tournaments. Do not infer the owner's
own lineup, current TTR or precise event boundaries from these columns alone.

## Identity and transfer

Name every history file <player_id>.csv. The filename stem equals the
exact player_id in the corresponding ranking table. This is the contract
between the configured context and player-analysis/team Flow. Do not use
opponent names, club names, registration positions or collection prefixes
as join keys. Match API identities only after verifying the ID namespace.
When identity or duplicate resources conflict, resolve or disclose the
ambiguity rather than picking an arbitrary file. Neither converter nor
script needs real data installed with the skill.

Direct transfer example (replace labels with the actual registered names
from the active context; the names below are illustrative):

```json
{
  "skill": "table-tennis",
  "script": "scripts/tt.py",
  "args": [
    "player-analysis",
    "--matches-file", "/work/input/matches.csv",
    "--player-id", "player-001",
    "--ratings-file", "/work/input/ratings.csv",
    "--windows", "10", "20",
    "--rating-kind", "ttr"
  ],
  "inputs": [
    {"name": "matches.csv", "context_file": "histories_opponent/player-001.csv"},
    {"name": "ratings.csv", "context_file": "current_ratings_opponent"}
  ]
}
```

Use the same call for the other club, with its own matching labels and ID.
The sandbox input filename may be matches.csv even if the source is
player-001.csv: the agent supplies the exact source identity as --player-id.
Do not reconstruct the CSV from model-visible rows or use OS tools to
search for a private context path. If current ratings are inline, their
registered label still works as context_file. Read a resource for identity
inspection only when necessary. Use --reference-ttr and optional
--reference-date instead of --ratings-file for an explicit scalar reference;
omit both if unavailable. See performance.md for output fields and
match-forecast.md for the integrated workflow.

The Python CSV parser enforces the required fields, types and bounds; the
full canonical headers are recommended for interoperability, not a new
breaking requirement. The filename-to-ID association is established by the
caller/Flow, since the sandbox receives explicitly named inputs.
