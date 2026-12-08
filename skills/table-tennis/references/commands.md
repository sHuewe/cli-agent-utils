# Commands

Every command below is invoked with agent__execute_skill_script using the exact
script path "scripts/tt.py" (including the scripts/ prefix, never "tt.py").

Example tool arguments:

```json
{"skill":"table-tennis","script":"scripts/tt.py","args":["win-probability","--player","1200","--opponent","1300","--rating-kind","ttr"]}
```

All examples run from the skill root; the command lines below are the script tool's args, not alternative script paths. IDs below are placeholders. Python 3.11+ with system timezone data (Europe/Berlin); no pip dependencies. Global --output goes before the command.

- `search-club --name "Example Club"` and `search-player --name "Example Player"`: targeted anonymous search, optional --page.
- `club-teams --club-number 12345 --association WTTV --season 26--27`: exact season filter, team_id, group_id, team_name and league_name.
- `team-players --team-id 123`: names and rank, no guaranteed Q-TTR.
- `team-schedule --team-id 123 --season 26--27`: opponent IDs and dates.
- `club-schedule --club-number 12345 --association WTTV --season 26--27`: detailed fixtures across the club (optional verified --club-slug).
- `group-schedule --association WTTV --season 26--27 --league x --group-id 456 --half gesamt`: complete detailed group schedule, normalized to flat schedule rows; x is the documented placeholder for the league URL slug.
- `next-matches --team-id 1234567 --season 26--27`: use verified ID directly, one schedule request per distinct team ID, no club lookup. Repeat --team-id for multiple teams. An explicit season is required. This simple mode does not provide home/away (is_home=null).
- `next-matches --team-id 1234567 --season 26--27 --association WTTV --group-id 456`: preferred detailed mode when group ID is known. One group schedule request; filters by explicit IDs. Optional --league accepts a verified URL slug (default x). For several IDs in the same group repeat --team-id. For IDs across groups within one club, use --association WTTV --club-number 12345 instead of --group-id, optional --club-slug. Returns is_home, opponent_team_id/name, meeting_id and location where supplied. Unknown schemas fail explicitly; no automatic retry via alternative endpoints.
- `next-matches --club-number 12345 --association WTTV --team "Erwachsene II (4er)" --season 26--27`: exact-name alternative, repeat --team for several teams, requires one club-teams lookup. Never guess team names from numbers. Do not mix --team and --team-id. Omit --date for the next upcoming match day; `--date 2026-12-07` filters to that exact local date only. Completed and cancelled fixtures are excluded when date is omitted; explicit date queries include historical fixtures. Use stdout for these small lookups.
- `group-roster --association WTTV --season 26--27 --league "Example League" --group-id 456 --half vr`: published roster pools and Q-TTR.
- `team-roster --association WTTV --season 26--27 --league "Example League" --group-id 456 --half vr --team-name "Example Club III"`: one exact published team.
- `team-results` and `team-statistics`: same group parameters plus --team-id 123 --team-name "Example Club III"; --half gesamt (default), vr or rr. team-results reads the detailed group schedule and filters by team ID (team-name retained for CLI compatibility); team-statistics uses the team-specific balance route with a verified URL slug.
- `league-table --association WTTV --group-id 456`: standings.
- `match-report --meeting-id 789`: meeting detail as supplied by the anonymous endpoint; may lack historical results.
- `team-analysis --association WTTV --season 26--27 --league "Example League" --group-id 456 --team-id 123 --team-name "Example Club III" --half vr --squad-size 4 --last-matches 5`: bounded heuristic. Exact team name as used by the roster/schedule; group slug can be supplied as --league.
- `doubles-analysis --team-id 123 --association WTTV --season 26--27 --group-id 456 --half gesamt --last-matches 10`: descriptive results for actual doubles pairs; optional verified --league (default x). One group schedule request plus up to 19 completed reports, default 10. For known meetings instead use `doubles-analysis --team-id 123 --team-name "Example Club III" --meeting-id 789 --meeting-id 790` (repeat IDs, omit group arguments). Team name only used for exact side identification if report IDs are missing. No ratings or simulations. Output groups unordered player-ID pairs with played, wins, losses, win_rate, sets and per-match evidence, skipped/missing reports and exclusion counts. See [doubles.md](doubles.md).
- `win-probability --player 1200 --opponent 1300 --rating-kind ttr`: one singles win probability for each player, using the existing TTR formula.
- `simulate-bundessystem --home 1400 1300 1200 1100 --away 1350 1250 1200 1050 --rating-kind ttr`: all ten games, 100 simulations by default. Optional `--n 10000`, `--seed 42` (default 0), `--home-doubles 1 4 2 3` and `--away-doubles 1 3 2 4` (positions of D1 then D2; both default to 1 2 3 4). Input ratings are in actual lineup order, not sorted.
For the CSV input and exact player_id join contract, see [context-contract.md](context-contract.md).
For a complete opponent analysis and forecast, see [match-forecast.md](match-forecast.md) for how to combine registered context resources, lineup history, player-analysis and simulation.

- `player-analysis --matches-file /work/input/matches.csv --player-id player-001 --ratings-file /work/input/ratings.csv --windows 10 20 --rating-kind ttr`: complete offline individual analysis. Alternatively use `--reference-ttr` and optional `--reference-date`; `--k 16` enables explicit event-chain checks. Use global `--output /output/result.json` for large output.
- `team-compare --analyses-file /work/input/analyses.json --subset all`: exact conditional pairwise strength tests and Holm-adjusted p-values; optional `--subset league`. Input is an array of player-analysis output objects, with unique player IDs.
- `performance-report --comparison-file /work/input/comparison.json`: deterministic German Markdown tables from team-compare results, including names and time windows; use global `--output /output/tables.md`.
- `assemble-report --tables-file /work/input/tables.md --interpretation-file /work/input/interpretation.md`: combine Markdown tables with a narrative; use global `--output /output/report.md`.
- `performance-rating --opponents 1200 1250 1300 1350 --wins 3 --reference-ttr 1200 --rating-kind ttr`: fitted performance rating and exact confidence interval.
- `performance-analysis --opponents 1200 1250 1300 1350 --wins 3 --player 1200 --rating-kind ttr`: expected versus actual wins, exact tail probabilities and performance rating.
- `performance-history --matches-file /work/input/matches.json --window 20 --stride 1 --rating-kind ttr`: rolling performance windows, optional historical player ratings. See [performance.md](performance.md) for all parameters, input format, interpretation and limitations.
- `ttr-calculate --player 1200 --opponents 1250 1300 --wins 1 --k 16 --rating-kind ttr`
- `ttr-scenarios --player 1200 --opponents 1250 1300 --k 16 --target 1210 --rating-kind qttr`

Win probability, Bundessystem simulation and TTR calculations don't make any network requests. Simulation returns all 11 possible scores sorted by simulated frequency, counts, Monte Carlo probabilities, exact conditional model probabilities, individual game probabilities and aggregate home win/draw/away win estimates. The full ten-game sequence is D1-D1, D2-D2, A1-B2, A2-B1, A3-B4, A4-B3, A1-B1, A2-B2, A3-B3, A4-B4 (DTTB WO E 6.3.1). Doubles use the mean TTR of their players as a heuristic. See data-sources.md for limitations. Prefer current TTR values explicitly supplied by the user or available in context files; published roster ratings are Q-TTR and may differ from daily TTR. With mixed rating types choose estimate. The target option gives null when the target is impossible in the event.
