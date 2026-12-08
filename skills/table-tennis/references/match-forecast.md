# Integrated opponent analysis and match forecast

Use this workflow for a request to analyze an upcoming opponent and predict a
team result, even if the user does not separately ask for lineup history,
individual performance or key matches. Scale the depth to the request.
For a narrowly specified probability with fixed lineups and ratings, use the
offline calculator directly. Use authorized installed scripts only, with
skill="table-tennis", script="scripts/tt.py". Read commands.md for syntax
and performance.md for statistical interpretation if not already available.
The canonical CSV and identity contract is in [context-contract.md](context-contract.md).

## 1. Identify and use available context first

- Inspect active skill configuration, inline context files, on-demand context
  catalog and any previously verified results. Resolve both teams' identities
  and available rating/history resources before starting new rating queries.
  The default team is a fallback, not proof of the requested fixture.
- Ranking CSVs have player_id,ttr,date and optionally player_name,club.
  Read an on-demand ranking file once when needed for identity matching.
  Join each relevant player to the exact history filename stem (player_id).
  API IDs must be verified to be in the same identity namespace; do not
  silently substitute a rank or an unrelated ID. Collection labels are arbitrary.
- History CSVs contain rated singles, including opponent rating, outcome and
  the owner's pre-event rating. They can span multiple teams and tournaments.
  The Spieler column names the opponent; Mannschaft is the opposing team,
  not the owner's team or singles position. Do not infer the owner's lineup
  from these files alone. Use match reports to establish actual team/position.
- Prefer current dated TTR provided by the user or configured context on
  **both sides**. Preserve its date and provenance. Do not replace it with a
  published Q-TTR, last pre-event TTR or a reconstructed rating merely because
  the latter is available. Query only missing information. If only a Q-TTR is
  known, mark it as a dated snapshot and the comparison as approximate.

## 2. Establish realistic lineups

Resolve the actual fixture, season, half, group, home/away and match system;
respect the stated own lineup and verify the applicable registration order.
Use team-analysis (recent reports, at most five per call), reusing existing
verified reports/results whenever possible. Its likely_players are an
attendance ranking, not a confirmed or ordered lineup. If available, inspect
the actual joint singles lineups and positions in a bounded recent sample,
rather than selecting only the first registered players or highest marginal
appearance counts. Distinguish singles appearances from doubles-only ones.
Report coverage and contradictions; do not treat missing reports as absences.
Use team-players/team-roster for necessary registration data; a substitute
outside the team pool may require verification of the applicable order.
Consider competing fixtures only if relevant. If the registration order is
unverified, label the scenario conditional rather than claiming legality.
Do not enumerate arbitrary permutations or invent availability probabilities.
If the opponent is uncertain, select a historically supported central
candidate and a small number of plausible alternatives; a full-strength
roster can be a labelled stress test, not the default prediction without
support. A user-confirmed lineup takes precedence over historical patterns.

When useful, include league results, table position and actual doubles
history (reuse bounded reports or doubles-analysis). Interpret home/away
results from the correct team perspective. Do not issue speculative API
retries or exceed provider access limits. If live data are unavailable,
use supplied data for explicitly conditional forecasts and state the gap.

## 3. Analyze player performance using the registered files

For relevant players of the fixed own lineup and plausible opponent lineups,
prefer player-analysis when a matching history is available. Use a single
analysis per unique player, reuse the results across scenarios and follow-ups.
Do not manually count or transcribe every CSV row, call ttr-calculate for
each past event, or fetch histories already registered in the context. The
script calculates season estimates, uncertainty, expectation diagnostics,
effective sample size and rolling windows. Do not require team-compare
unless the question also needs formal pairwise inference.

Example (all names and labels are illustrative; replace them with actual
registered labels; either inline or resource mode works for ratings):

```json
{"skill":"table-tennis","script":"scripts/tt.py","args":["player-analysis","--matches-file","/work/input/matches.csv","--player-id","player-001","--ratings-file","/work/input/ratings.csv","--windows","10","20","--rating-kind","ttr"],"inputs":[{"name":"matches.csv","context_file":"histories_opponent/player-001.csv"},{"name":"ratings.csv","context_file":"current_ratings_opponent"}]}
```

If only a suitable explicit reference rating is available, use
--reference-ttr and optionally --reference-date instead of --ratings-file.
The reference date, if supplied, must not precede the last recorded match;
a historic Q-TTR snapshot cannot be presented as a current comparison.
Without a suitable reference, omit both reference options and still analyze
the history. Do not invent missing names, dates, ratings or resource labels.
Use --rating-kind ttr for genuine TTR inputs, qttr/estimate for approximate
or mixed inputs. Use direct context_file transfers for both teams. For large
outputs use the global --output /output/result.json before the subcommand
and inspect/reuse the returned registered artifact through authorized tools;
never invent a workspace path or use read_skill_resource for an artifact.

Use a consistent history scope: for example all rated singles from the
available season, or league-only estimates for a league forecast if league
coverage is identifiable for both sides. The compact rolling windows in
player-analysis cover all supplied singles, not necessarily league-only.
Disclose differences in dates, coverage or sample selection; do not silently
mix window and season estimates. Report the fit, interval, sample size,
reference TTR/date and gap. A reconstructed post-event rating (if requested
or needed and justified by complete data and an explicit K assumption) is
not the same as a performance estimate. No finite performance estimate
exists with all wins or all losses; use a labelled reference-rating fallback
for forecasting rather than an arbitrary cap. Wide intervals and very few
informative games warrant caution, not false precision. Rolling windows
are descriptive, not tests of improvement.

## 4. Compare forecasts consistently

Keep the legal singles order fixed for each selected lineup, and use the
actual confirmed doubles positions or a clearly labelled pairing assumption.
Only use simulate-bundessystem for the complete ten-game Bundessystem.

- Baseline: use the best available dated TTR for every selected player
  (label Q-TTR or other approximate fallbacks individually).
- Season-performance sensitivity: where history supports a finite estimate,
  use season performance for players on **both teams**, applying the same
  history scope and fallback rule. The simulator accepts integer ratings;
  round finite in-range estimates to the nearest integer, disclose this
  and use rating-kind estimate. Do not invent a finite value for an
  unbounded estimate or silently clamp out-of-range estimates. If a
  substantial fraction is missing or uncertain, state this limitation.
  A performance scenario is not automatically more predictive than the
  current-rating baseline.
- Lineup or recent-form sensitivity: vary one factor at a time (hold all
  other ratings, player order and doubles assumptions fixed where valid;
  explain necessary positional changes after a substitution). Apply a
  common recent-form criterion to both teams if using form as a general
  scenario; an isolated player change is a labelled sensitivity test,
  not a replacement central forecast. Do not assign probabilities to
  lineup scenarios without evidence.

Use exact win/draw/loss probabilities and exact score distribution from
simulate-bundessystem for comparisons, not Monte Carlo noise. Cite the
scenario's actual input and result, and ensure the numbers agree with
saved evidence. Record material revisions with agent__update_evidence.
Conditional probabilities do not include uncertainty about who plays
or the fitted ratings; scenario ranges are not confidence intervals.

## 5. Explain what decides the match

Report the likely lineup and alternatives, with the evidence and its
coverage; summarize the relevant players' current ratings and performance
findings; provide a compact scenario table with exact win/draw/loss and
most likely score. Use the simulator's actual individual game list to
explain the forecast: expected wins in the upper and lower singles pairs
and doubles, favorable and difficult individual matchups, and key games.
Sum the relevant game probabilities with an authorized calculator if needed.
In the full four-player Bundessystem each selected player plays exactly
two singles, both against the corresponding opposing pair; do not count
three games against a single opponent or infer extra matchups. A good
individual record can coexist with a difficult team forecast. Address
position-specific user observations at that scope rather than correcting
them using a player's aggregate season record.

Distinguish observations, deterministic conditional calculations and
hypotheses. Do not assert availability, eligibility, actual form, or
calibrated real-world probabilities beyond the evidence. When the user
challenges a result, check the relevant model inputs and game breakdown;
revise only when new evidence or a demonstrable error warrants it.
