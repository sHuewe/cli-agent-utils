# Historical doubles analysis

For sandbox calls always use skill="table-tennis" and script="scripts/tt.py" (including scripts/), with the subcommand and flags as args.

Use this to compare observed partnerships for one team, not to predict every possible pairing.

```bash
python scripts/tt.py doubles-analysis --team-id 123 --association WTTV --season 26--27 --group-id 456 --half gesamt --last-matches 10
```

The team ID, association, season and group ID must be verified. The optional league URL slug defaults to x. The default window is the last 10 completed team meetings, or up to 19 at most, within the selected half (gesamt, vr, rr). The script makes one group schedule request and at most one report request per selected meeting. Missing reports are not replaced with older meetings. Cancelled or scheduled fixtures and uncompleted reports are excluded.

If verified meeting IDs already exist, use:

```bash
python scripts/tt.py doubles-analysis --team-id 123 --team-name "Example Club III" --meeting-id 789 --meeting-id 790
```

This mode needs no schedule or group arguments. The exact team name is only needed when report IDs are unavailable; it must not be a guessed alias. Repeated IDs are deduplicated.

Each pair is keyed by its two player IDs regardless of partner order. The result gives played, wins, losses, win_rate (0..1), sets_won, sets_lost, and actual matches including opponent pair, date if known, home/away and meeting ID. Pairs are sorted by sample size, then wins, not a calibrated strength ranking. Missing reports, unverified team identity, unknown game types and incomplete/invalid scores are reported separately. Explicitly flagged walkovers are excluded; unflagged walkovers may not be distinguishable from results. No result for a pair means no countable observation in the selected sample, not zero wins or poor performance.

Interpret sample size, time window and opponent strength before comparing raw win rates. No current TTR or historical opponent TTR is fetched. This is separate from the Monte-Carlo model: the simulation still uses the arithmetic mean of the two singles ratings as its doubles heuristic.
