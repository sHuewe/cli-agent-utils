"""Validated CSV ingestion and deterministic individual/team performance analysis."""
import csv
import io
import json
import math
import re
from datetime import date
from itertools import combinations, groupby
from pathlib import Path

from performance import (MAX_INPUT_BYTES, MAX_MATCHES, _confidence, _probability, _opponents, _validate_wins,
                         performance_rating, performance_analysis, performance_history,
                         validate_matches)
from ttr import _rating, calculate

CONFIDENCE_LEVELS = (.68, .80, .90, .95, .99)
MAX_PLAYERS = 32
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
_UINT = re.compile(r"[0-9]{1,4}\Z")
_REQUIRED = {"Datum", "TTR_Gegner", "Ergebnis", "TTR_INITIAL"}


def player_id(value):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError("player_id must be 1..64 ASCII letters, digits, underscores or hyphens")
    return value


def _integer(value):
    if not isinstance(value, str) or not _UINT.fullmatch(value):
        raise ValueError("TTR must be an integer in 0..4000")
    return _rating(int(value))


def _date(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("Date must use ISO YYYY-MM-DD")
    return value


def _csv_rows(path, required, max_rows):
    with Path(path).open("rb") as source:
        raw = source.read(MAX_INPUT_BYTES + 1)
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError("CSV input exceeds byte limit")
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    fields = reader.fieldnames or []
    if len(set(fields)) != len(fields) or not required <= set(fields):
        raise ValueError("CSV requires unique headers including: " + ", ".join(sorted(required)))
    rows = []
    for row in reader:
        if len(rows) >= max_rows:
            raise ValueError("CSV row count exceeds limit")
        if None in row or any(value is None for value in row.values()):
            raise ValueError(f"CSV line {reader.line_num}: wrong column count")
        rows.append((reader.line_num, row))
    if not rows:
        raise ValueError("CSV contains no data rows")
    return rows, set(fields)


def read_match_csv(path):
    rows, fields = _csv_rows(path, _REQUIRED, MAX_MATCHES)
    result = []
    for line, row in rows:
        try:
            score = row["Ergebnis"]
            if score not in {"3:0", "3:1", "3:2", "0:3", "1:3", "2:3"}:
                raise ValueError("Ergebnis must be a completed best-of-five singles score")
            match = {"date": _date(row["Datum"]), "opponent_rating": _integer(row["TTR_Gegner"]),
                     "player_rating": _integer(row["TTR_INITIAL"]), "won": score.startswith("3:")}
            # Empty Mannschaft means non-league only when the optional column is present.
            league = bool(row["Mannschaft"].strip()) if "Mannschaft" in fields else None
            result.append((match, league))
        except (ValueError, TypeError) as exc:
            raise ValueError(f"CSV line {line}: {exc}") from exc
    # Stable date sort; same-day source order is preserved.
    result.sort(key=lambda pair: pair[0]["date"])
    return validate_matches([match for match, _ in result]), [league for _, league in result]


def read_matches(path):
    if Path(path).suffix.lower() == ".csv":
        return read_match_csv(path)[0]
    with Path(path).open("rb") as source:
        raw = source.read(MAX_INPUT_BYTES + 1)
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError("Match input exceeds byte limit")
    return validate_matches(json.loads(raw.decode("utf-8")))


def current_rating(path, identity):
    rows, _ = _csv_rows(path, {"player_id", "ttr", "date"}, MAX_PLAYERS * 16)
    records = {}
    seen = set()
    for line, row in rows:
        try:
            key = player_id(row["player_id"])
            if key.casefold() in seen:
                raise ValueError("Duplicate player_id in current ratings")
            seen.add(key.casefold())
            records[key] = {"ttr": _integer(row["ttr"]), "date": _date(row["date"])}
            for field in ("player_name", "club"):
                value = row.get(field, "").strip()
                if value:
                    records[key][field] = value
        except (ValueError, TypeError) as exc:
            raise ValueError(f"Ratings CSV line {line}: {exc}") from exc
    if identity not in records:
        raise ValueError("No current TTR for the requested exact player_id")
    return records[identity]


def _compact_analysis(result):
    return {k: v for k, v in result.items() if k not in {"baseline_ratings", "win_probabilities"}}


def _fit(rows, reference):
    opponents = [row["opponent_rating"] for row in rows]
    wins = sum(row["won"] for row in rows)
    fit = performance_rating(opponents, wins, reference_ttr=reference)
    estimate = fit["performance_ttr"]
    information = None
    if estimate is not None:
        variance = math.fsum(_probability(estimate, o)*_probability(o, estimate) for o in opponents)
        information = {"fisher_information": (math.log(10)/150)**2 * variance,
                       "equivalent_equal_strength_matches": 4 * variance,
                       "evaluation_ttr": estimate}
    intervals = [performance_rating(opponents, wins, confidence=level,
                                    reference_ttr=reference)["confidence_interval"]
                 for level in CONFIDENCE_LEVELS]
    return {"fit": fit, "confidence_intervals": intervals, "information": information,
            "historical_baseline": _compact_analysis(performance_analysis(
                opponents, wins, [row["player_rating"] for row in rows], reference_ttr=reference)),
            "current_baseline": (_compact_analysis(performance_analysis(
                opponents, wins, reference, reference_ttr=reference)) if reference is not None else None),
            "sufficient_statistics": {"opponent_ratings": opponents, "wins": wins}}


def _chain(rows, reference, k, reference_date):
    if k is None:
        return None
    if type(k) is not int or k not in range(16, 33, 4):
        raise ValueError("K must be 16, 20, 24, 28 or 32")
    events = []
    for day, group in groupby(rows, key=lambda row: row["date"]):
        batch = list(group)
        ratings = {row["player_rating"] for row in batch}
        if len(ratings) != 1:
            events.append({"date": day, "status": "ambiguous_same_day_events"})
            continue
        initial = next(iter(ratings))
        result = calculate(initial, [row["opponent_rating"] for row in batch],
                           sum(row["won"] for row in batch), k)
        events.append({"date": day, "status": "calculated", "initial": initial,
                       "expected_wins": result["expected_wins"], "delta": result["delta"],
                       "calculated_final": result["new_rating"]})
    for left, right in zip(events, events[1:]):
        if left["status"] == right["status"] == "calculated":
            left["next_observed_initial"] = right["initial"]
            left["matches_next_observed"] = left["calculated_final"] == right["initial"]
    last = events[-1]
    if last["status"] == "calculated" and reference is not None and (
            reference_date is None or reference_date >= last["date"]):
        last["matches_current_reference"] = last["calculated_final"] == reference
    return {"k_assumption": k, "events": events,
            "limitations": "Assumes one rated event per date with complete singles, fixed K and no other adjustments; "
                           "differences do not establish missing or invalid records."}


def player_analysis(rows, identity=None, reference=None, reference_date=None, windows=(10, 20),
                    stride=5, k=None, league_flags=None, player_name=None, club=None):
    rows = validate_matches(rows)
    if not all("date" in row and "player_rating" in row for row in rows):
        raise ValueError("player-analysis requires date and player_rating for every singles")
    if identity is not None:
        player_id(identity)
    if reference is not None:
        _rating(reference)
    if reference_date is not None:
        _date(reference_date)
        if reference_date < rows[-1]["date"]:
            raise ValueError("Current rating date precedes the last recorded match")
    if (not isinstance(windows, (tuple, list)) or not 1 <= len(windows) <= 5
            or any(type(w) is not int or not 2 <= w <= 100 for w in windows)
            or len(set(windows)) != len(windows) or type(stride) is not int
            or not 1 <= stride <= 100):
        raise ValueError("Provide 1..5 distinct windows of 2..100 and a stride of 1..100")
    history = []
    for window in windows:
        if window > len(rows):
            history.append({"window": window, "status": "insufficient_matches"})
            continue
        result = performance_history(rows, window=window, stride=min(stride, window),
                                     reference_ttr=reference)
        # Keep a compact pointwise history; the full history command remains available.
        keys = ("start_match", "end_match", "start_date", "end_date", "matches", "wins",
                "performance_ttr", "estimate_status", "confidence_interval", "reference_ttr",
                "expected_wins", "wins_above_expectation", "two_sided_p_value")
        history.append({"window": window, "stride": result["stride"], "status": "calculated",
                        "windows": [{key: entry[key] for key in keys} for entry in result["windows"]],
                        "latest_difference_to_current_reference": result["latest_difference_to_current_reference"]})
    league = None
    if league_flags is not None and all(type(flag) is bool for flag in league_flags):
        if len(league_flags) != len(rows):
            raise ValueError("League flags must match the history")
        subset = [row for row, flag in zip(rows, league_flags) if flag]
        if subset:
            league = _fit(subset, reference)
    return {"player_id": identity, "player_name": player_name, "club": club,
            "reference_ttr": reference, "reference_date": reference_date,
            "start_date": rows[0]["date"], "end_date": rows[-1]["date"],
            "all_singles": _fit(rows, reference), "league_singles": league,
            "history": history, "ttr_chain": _chain(rows, reference, k, reference_date),
            "limitations": ["Constant latent strength and independent singles with fixed known opponent ratings.",
                            "Historical baseline tails are conditional model diagnostics, not calibrated longitudinal tests.",
                            "Overlapping windows have pointwise intervals; no significance of change is established.",
                            "Performance estimates are not official TTR values or lineup eligibility rules."]}


def _logsum(values):
    top = max(values, default=-math.inf)
    return top + math.log(math.fsum(math.exp(v-top) for v in values)) if math.isfinite(top) else top


def _log_weights(opponents):
    # Coefficients of prod(1 + exp(-beta*r_i) x). Centering all odds
    # by the same value cancels after conditioning on the total wins.
    beta = math.log(10)/150
    weights = [0.]
    for opponent in opponents:
        odds = beta*(2000-opponent)
        nxt = [-math.inf]*(len(weights)+1)
        for j, value in enumerate(weights):
            nxt[j] = _logsum([nxt[j], value])
            nxt[j+1] = _logsum([nxt[j+1], value+odds])
        weights = nxt
    return weights


def _bisect(fn, target):
    lo, hi = -16000., 16000.
    for _ in range(50):
        mid = (lo+hi)/2
        if fn(mid) < target:
            lo = mid
        else:
            hi = mid
    return (lo+hi)/2


def _pair(left, right, confidence):
    ida, wa, na, weights_a = left
    idb, wb, nb, weights_b = right
    total = wa+wb
    low, high = max(0, total-nb), min(na, total)
    support = list(range(low, high+1))
    base = [weights_a[k]+weights_b[total-k] for k in support]
    beta = math.log(10)/150

    def probabilities(delta):
        logs = [value+beta*delta*(k-low) for k, value in zip(support, base)]
        norm = _logsum(logs)
        return [math.exp(value-norm) for value in logs]

    def lower(delta):
        return math.fsum(p for k,p in zip(support, probabilities(delta)) if k <= wa)

    def upper(delta):
        return math.fsum(p for k,p in zip(support, probabilities(delta)) if k >= wa)

    alpha = (1-confidence)/2
    finite = low < wa < high
    estimate = _bisect(lambda d: math.fsum(k*p for k,p in zip(support, probabilities(d))), wa) if finite else None
    status = ("unidentified" if low == high else "finite" if finite else
              "positive_infinity" if wa == high else "negative_infinity")
    p_value = min(1., 2*min(lower(0.), upper(0.)))
    return {"player_a": ida, "player_b": idb, "difference_ttr_a_minus_b": estimate,
            "estimate_status": status,
            "confidence_interval": {"level": confidence,
                                    "lower": _bisect(upper, alpha) if wa > low else None,
                                    "upper": _bisect(lambda d: -lower(d), -alpha) if wa < high else None},
            "p_value": p_value}


def team_compare(analyses, confidence=.95, subset="all"):
    _confidence(confidence)
    if subset not in {"all", "league"}:
        raise ValueError("Invalid subset")
    if isinstance(analyses, dict) and set(analyses) == {"iterations"}:
        iterations = analyses["iterations"]
        if not isinstance(iterations, list) or any(
                not isinstance(entry, dict) or set(entry) != {"id", "output"} for entry in iterations):
            raise ValueError("Invalid Flow foreach aggregate")
        analyses = [entry["output"] for entry in iterations]
    if not isinstance(analyses, list) or not 1 <= len(analyses) <= MAX_PLAYERS:
        raise ValueError(f"Provide 1..{MAX_PLAYERS} player analyses")
    players = []
    seen = set()
    excluded = []
    summaries = []
    rating_kinds = set()
    for analysis in analyses:
        if not isinstance(analysis, dict):
            raise ValueError("Expected player-analysis JSON objects")
        if "data" in analysis:
            if analysis.get("command") != "player-analysis":
                raise ValueError("Expected player-analysis results")
            analysis = analysis["data"]
        if not isinstance(analysis, dict):
            raise ValueError("Invalid player-analysis data")
        identity = player_id(analysis.get("player_id"))
        rating_kinds.add(analysis.get("rating_kind", "estimate"))
        if identity.casefold() in seen:
            raise ValueError("Duplicate player_id in team comparison")
        seen.add(identity.casefold())
        fit = analysis["all_singles" if subset == "all" else "league_singles"]
        if fit is None:
            excluded.append(identity)
            continue
        sufficient = fit["sufficient_statistics"]
        opponents = sufficient["opponent_ratings"]
        wins = sufficient["wins"]
        # Revalidate and recompute from sufficient statistics, never trust fitted values.
        opponents = _opponents(opponents)
        _validate_wins(wins, len(opponents))
        players.append((identity, wins, len(opponents), _log_weights(opponents)))
        # Retain useful compact individual evidence for the report. Raw rolling
        # windows remain in the per-player results, not in the model prompt.
        summary = {"player_id": identity, "player_name": analysis.get("player_name"),
                   "club": analysis.get("club"),
                   "start_date": analysis.get("start_date") if subset == "all" else None,
                   "end_date": analysis.get("end_date") if subset == "all" else None,
                   "reference_ttr": analysis.get("reference_ttr"),
                   "reference_date": analysis.get("reference_date"),
                   "fit": performance_rating(opponents, wins, confidence, analysis.get("reference_ttr")),
                   "information": fit.get("information"),
                   "historical_expected_wins": fit.get("historical_baseline", {}).get("expected_wins"),
                   "historical_wins_above_expectation": fit.get("historical_baseline", {}).get("wins_above_expectation"),
                   "historical_model_p_value": fit.get("historical_baseline", {}).get("two_sided_p_value"),
                   "current_expected_wins": (fit.get("current_baseline") or {}).get("expected_wins"),
                   "current_model_p_value": (fit.get("current_baseline") or {}).get("two_sided_p_value")}
        if subset == "all":
            summary["history_endpoints"] = [
                {"window": h["window"], "status": h["status"],
                 **({"first": h["windows"][0], "last": h["windows"][-1]}
                    if h["status"] == "calculated" else {})}
                for h in analysis.get("history", [])]
        summaries.append(summary)
    players.sort(key=lambda row: row[0])
    pairs = [_pair(a, b, confidence) for a,b in combinations(players, 2)]
    by_id = {summary["player_id"]: summary for summary in summaries}
    for pair in pairs:
        for side in ("a", "b"):
            pair[f"player_{side}_name"] = by_id[pair[f"player_{side}"]]["player_name"]
    ordered = sorted(pairs, key=lambda result: result["p_value"])
    previous = 0.
    for i, result in enumerate(ordered):
        previous = max(previous, min(1., (len(ordered)-i)*result["p_value"]))
        result["holm_adjusted_p_value"] = previous
        result["significant_after_holm"] = previous <= 1-confidence
    def sort_key(summary):
        fit = summary["fit"]
        order = {"positive_infinity": 0, "finite": 1, "negative_infinity": 2}
        return (order[fit["estimate_status"]], -(fit["performance_ttr"] or 0), summary["player_id"])

    return {"subset": subset, "players": [row[0] for row in players], "excluded": excluded,
            "rating_kind": next(iter(rating_kinds)) if len(rating_kinds) == 1 else "estimate",
            "player_summaries": sorted(summaries, key=sort_key),
            "confidence": confidence, "pairs": pairs,
            "method": "Exact conditional logistic win-count comparison: condition on combined wins, eliminating common strength. "
                      "Estimate and interval are for A minus B, with pointwise equal-tailed intervals; Holm adjusts pairwise p-values.",
            "limitations": "Independent singles and fixed opponent ratings; correlated or duplicated head-to-head observations, "
                           "rating uncertainty and changing strength are not modeled. No official roster order or equivalence claim."}
