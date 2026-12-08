# Player performance analysis

All commands are deterministic, offline and use Python's standard library.
For EVERY sandbox tool call use skill="table-tennis", script="scripts/tt.py"
(not "tt.py"), and pass the command and flags as args. For matches-file
inputs supply the JSON as an explicit named input and refer to it under /work/input.

Example tool arguments:
```json
{"skill":"table-tennis","script":"scripts/tt.py","args":["performance-analysis","--matches-file","/work/input/matches.json","--reference-ttr","1203","--rating-kind","ttr"],"inputs":[{"name":"matches.json","text":"[{\"date\":\"2026-09-10\",\"opponent_rating\":1250,\"won\":true,\"player_rating\":1200}]"}]}
```
No official TTR is calculated or updated by these commands.

## CSV contract (one player per file)

The canonical field/identity/transfer contract is in [context-contract.md](context-contract.md).
The following summarizes the existing parser and its statistical use.

UTF-8 (optional BOM), comma separator, unique case-sensitive headers.
Required: Datum (ISO YYYY-MM-DD), TTR_Gegner and TTR_INITIAL (integer
pre-event ratings 0..4000), Ergebnis (3:0, 3:1, 3:2, 0:3, 1:3, 2:3).
Optional Mannschaft (nonempty for league; blank for non-league) and Spieler
(opponent display field, ignored for calculations); extra columns are ignored.
Only completed rated singles; the data owner must exclude walkovers/doubles.
Rows are stably sorted by date; preserve actual order within one day.
Invalid rows fail with a line-specific error. Existing JSON input remains supported.

```csv
Datum,Mannschaft,Spieler,TTR_Gegner,Ergebnis,TTR_INITIAL
2026-10-01,league-opponent-001,opponent-001,1250,3:1,1200
2026-10-01,league-opponent-001,opponent-002,1190,1:3,1200
```

Current ratings are separate: UTF-8 CSV with unique exact player_id, ttr,
date (ISO). Optional player_name and club are display metadata passed through
individual and team results, not keys or model parameters. Each history filename in the team flow is player_id.csv;
player_id uses ASCII letters, digits, underscores or hyphens, 1..64 characters.

```csv
player_id,ttr,date
player-001,1203,2026-10-02
```

Direct context transfer (no need to copy raw CSV into tool arguments). Both inline and resource
mode ratings files support context_file inputs; use the actual configured
labels for each club, not the illustrative labels below. Match the exact
player_id to the history filename stem. The reference is optional; if no
suitable current reference exists, omit --ratings-file/--reference-ttr.
For integrated opponent forecasts see [match-forecast.md](match-forecast.md).

```json
{"skill":"table-tennis","script":"scripts/tt.py","args":["player-analysis","--matches-file","/work/input/matches.csv","--player-id","player-001","--ratings-file","/work/input/ratings.csv","--rating-kind","ttr"],"inputs":[{"name":"matches.csv","context_file":"histories/player-001.csv"},{"name":"ratings.csv","context_file":"current_ratings"}]}
```

player-analysis returns all-singles and (when identifiable) league-only fits,
68/80/90/95/99% exact intervals, Fisher information at finite fitted strength,
historical and current baseline expectations separately, compact rolling
windows (default 10 and 20, stride 5), and optional daily event-chain diagnostics
with explicit --k. Too-short windows are reported as unavailable. One event per
date and fixed K are assumptions; ambiguous same-day initial ratings are not
silently chained. An unbounded estimate has null information at the estimate.
Use --output /output/result.json before the subcommand for large output.

team-compare accepts a JSON array of player-analysis outputs or the Flow foreach aggregate {"iterations":[{"id":"...","output":{...}}]}. It conditions on
combined wins in each pair under the logistic model; the common strength
nuisance parameter cancels. It computes the conditional MLE and exact
equal-tailed interval for strength A minus B and a conservative two-sided test
of zero difference. A null estimate/bound can be unbounded or unidentified
(see estimate_status). Holm correction controls the pairwise family under the
model; intervals are pointwise, not simultaneous. Independence, fixed
opponent ratings, and constant latent strength are assumptions; shared
head-to-head games or correlated histories can violate independence.
Non-significance is not equivalence and never determines legal roster order.

## Inputs and commands

For aggregate data, supply one opponent rating per rated singles and the
total number of wins. The TTR logistic model needs only that total to fit
a constant-strength rating; it does not need the identity of the defeated
opponents conditional on the supplied opponent ratings.

```bash
python scripts/tt.py performance-rating --opponents 1200 1250 1300 1350 --wins 3 --reference-ttr 1200 --rating-kind ttr
python scripts/tt.py performance-analysis --opponents 1200 1250 1300 1350 --wins 3 --player 1200 --rating-kind ttr
```

All commands accept `--confidence` (default 0.95, range 0.68..0.999),
`--reference-ttr` (optional comparison rating), and `--rating-kind`
(`ttr`, `qttr`, `estimate`; default estimate). Use ttr for actual TTR
data, qttr for Q-TTR-based estimates and estimate for mixed/approximate
ratings. Ratings supplied by the caller must be integer values 0..4000;
the fitted continuous performance value is not restricted to that range.

Alternatively pass `--matches-file /work/input/matches.json` in place of
`--opponents` and `--wins` (required for history). Provide an explicit
sandbox input file, with an array of singles in oldest-first order:

```json
[
  {"date":"2026-09-10","opponent_rating":1250,"won":true,"player_rating":1200},
  {"date":"2026-09-10","opponent_rating":1180,"won":false,"player_rating":1200},
  {"date":"2026-09-17","opponent_rating":1290,"won":true,"player_rating":1201}
]
```

Only `opponent_rating` and boolean `won` are mandatory. Optional dates
must be ISO YYYY-MM-DD, nondecreasing, and supplied for every row or none.
Preserve actual order for multiple matches on the same day. Optional
`player_rating` is the own pre-event rating and must be present for every
row or none. Use the same own pre-event rating for all singles of a rated
event. Exclude doubles, unrated walkovers and incomplete records; report
coverage limitations. Do not fabricate ratings. At most 200 singles and
128,000 bytes of JSON input are accepted.

For analysis, supply either `--player` (a fixed reference baseline for
expected wins) or per-row own ratings, never both. With a fixed baseline,
the performance gap is relative to that baseline unless `--reference-ttr`
explicitly overrides it. With historical baselines the current reference
is optional and independent of the expectation calculation.

```bash
python scripts/tt.py --output /output/history.json performance-history --matches-file /work/input/matches.json --window 20 --stride 1 --reference-ttr 1200 --rating-kind ttr
```

History requires at least one full window (default 20, min 2, max 100).
Stride defaults to one singles (1..window); the final full window is always
included. Each window contains the same performance estimate and interval
and, when own ratings are supplied, the expectation and test statistics.
With historical own ratings the window's reference is the last pre-match
own rating, not a post-event rating. An optional current reference is
compared separately with the latest window. With no per-row ratings a fixed
`--player` provides the expectation baseline; `--reference-ttr` provides
the comparison reference. Without either, only fitted performance is returned.
For large histories use the global --output option before the command.

## Statistical interpretation

For each opponent rating r_i and hypothetical constant player strength R,
the win probability is p_i(R) = 1/(1+10^((r_i-R)/150)). The maximum-likelihood
estimate satisfies sum(p_i(R)) = observed wins. If every singles is won
or lost there is no finite maximum-likelihood estimate: the JSON value is
null with estimate_status positive_infinity or negative_infinity.
No artificial caps or pseudo-wins are introduced.

The confidence interval is found by inverting exact inclusive
Poisson-binomial win-count tails at (1-confidence)/2. A null lower or upper
limit means negative or positive infinity, respectively. The discrete
equal-tailed interval is conservative under the fixed-rating independent
Bernoulli model. Report both bounds and sample size; a wide interval is
important information, not a defect.

For performance-analysis the expected wins are sum(p_i), variance is
sum(p_i*(1-p_i)), and the standard deviation is the square root of that
variance. Each probability uses the supplied baseline (fixed or pre-event
player rating). The inclusive probability of at least the observed wins
is the one-sided overperformance p-value; at most is the corresponding
underperformance value. The conservative two-sided p-value is twice the
smaller inclusive tail, capped at one. Exact tails are computed by
convolution, not a normal approximation or random simulation. The
standardized residual is descriptive, not a normal-test p-value.

These calculations condition on fixed known ratings and independent singles.
They do not account for opponent rating error, changing skill, selection of
matches, correlated results, or the fact that updated historical baselines
may depend on earlier results. Historical/current Q-TTR snapshots are not
verified historical TTR. Consequently tests with adaptive historical
baselines are conditional model diagnostics, not calibrated longitudinal
tests. Overlapping rolling windows are dependent; their intervals and tests
are pointwise, not simultaneous or adjusted for multiple comparisons.
Performance estimates are not official TTR, evidence of causation, or
guaranteed future ratings.


## Interpreting individual and team results

Use the verified deterministic result as the evidence base; do not infer missing
statistics from player IDs or invent identities or club affiliations. Report
sample size, performance TTR and interval, reference TTR/date, and difference
to that reference. Keep historical calibration (actual versus expected wins
at each pre-event rating) distinct from comparison with the current TTR
(fixed baseline and fitted constant strength). Use the actual p-values and
confidence levels; a failure to reject is not proof of equivalence or of
correct calibration.

Interpret Fisher information and equivalent_equal_strength_matches at the
finite fitted strength: a match against a comparable opponent supplies more
information than a nearly predetermined match. The effective count is not
an additional sample or an independent observation. A missing fitted strength
or information value is not zero. Explain first/latest rolling windows with
their interval and coverage; do not infer significant improvement or decline
from point estimates or overlapping windows alone. If a window is unavailable,
state that there are insufficient matches.

For team-compare, use the direct conditional difference A minus B, its
pointwise interval, and the Holm-adjusted p-value/significance across the
reported family of pairs. Do not rank players by individual interval overlap
or infer that inconclusive differences are zero. Distinguish the sign of the
estimated difference from statistically supported ordering. Use estimate_status
to explain unbounded or unidentified differences; never fabricate finite
values. State the subset and rating kind and the assumptions (constant latent
strength, fixed opponent ratings, independence; possible correlated histories
and repeated head-to-head observations). Official lineup eligibility and
registered order remain separate from statistical performance; do not
recommend reordering contrary to the applicable registration.


## Deterministic Markdown report

```bash
python scripts/tt.py --output /output/tables.md performance-report --comparison-file /work/input/comparison.json
python scripts/tt.py --output /output/report.md assemble-report --tables-file /work/input/tables.md --interpretation-file /work/input/interpretation.md
```

The first command accepts the complete team-compare JSON result (or its data
object) and emits UTF-8 Markdown rather than the usual JSON envelope. It renders
names with ID fallback and collision disambiguation, exact analyzed dates (all
singles), rating snapshot dates, record and win rate, performance and intervals,
effective equal-strength matches, separate historical/current expectation
diagnostics, all requested first/latest window endpoints including unavailable
windows, and all pairwise estimates and raw/Holm-adjusted p-values. Values are
rounded for display only; significance uses the original unrounded statistics.
Unbounded and unidentified estimates are distinct from missing data. No ranking
by point estimates establishes a statistically proven order. The second command
appends a nonempty narrative to the tables without regenerating the numerical
content. Both are offline, require only Python's standard library, and write
Markdown when --output is supplied. No trend test is performed.
