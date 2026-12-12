"""Offline performance ratings and exact conditional win-count inference."""
import math
from datetime import date

from ttr import _rating

MAX_MATCHES = 200
MAX_HISTORY_WINDOW = 100
MAX_INPUT_BYTES = 128_000


def _probability(player, opponent):
    # The fitted rating is continuous and need not be within the input range.
    return 1 / (1 + 10 ** ((opponent - player) / 150))


def _opponents(values):
    if not isinstance(values, (list, tuple)) or not 1 <= len(values) <= MAX_MATCHES:
        raise ValueError(f"Provide 1..{MAX_MATCHES} rated singles")
    return [_rating(value) for value in values]


def _validate_wins(wins, n):
    if type(wins) is not int or not 0 <= wins <= n:
        raise ValueError("Wins must be between zero and number of singles")


def _confidence(value):
    if type(value) not in (int, float) or not .68 <= value <= .999:
        raise ValueError("Confidence must be in 0.68..0.999")
    return value


def _cdf(probabilities, losses, k):
    """P(X <= k), truncated Poisson-binomial convolution.

    Supply complementary probabilities directly to avoid cancellation for
    highly unequal ratings. No Gaussian approximation.
    """
    if k < 0:
        return 0.0
    if k >= len(probabilities):
        return 1.0
    mass = [1.0] + [0.0] * k
    for i, (p, q) in enumerate(zip(probabilities, losses), 1):
        for j in range(min(i, k), 0, -1):
            mass[j] = mass[j] * q + mass[j-1] * p
        mass[0] *= q
    return min(1.0, math.fsum(mass))


def _tails(player_ratings, opponents, wins):
    p = [_probability(a, b) for a, b in zip(player_ratings, opponents)]
    q = [_probability(b, a) for a, b in zip(player_ratings, opponents)]
    lower = _cdf(p, q, wins)
    upper = _cdf(q, p, len(p)-wins)
    return p, q, lower, upper


def _root(increasing, target):
    # These bounds bracket all finite roots for supported input ratings,
    # sample sizes and confidence levels, including extreme outcomes.
    lo, hi = -5000.0, 9000.0
    for _ in range(40):
        mid = (lo + hi) / 2
        if increasing(mid) < target:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-5:
            break
    return (lo + hi) / 2


def performance_rating(opponents, wins, confidence=.95, reference_ttr=None):
    """Constant-strength maximum likelihood estimate and exact tail interval.

    Null estimate/bound denotes an infinite limit, never an arbitrary cap.
    """
    opponents = _opponents(opponents)
    n = len(opponents)
    _validate_wins(wins, n)
    confidence = _confidence(confidence)
    if reference_ttr is not None:
        _rating(reference_ttr)
    alpha = (1-confidence)/2

    def probs(r):
        return ([_probability(r, o) for o in opponents],
                [_probability(o, r) for o in opponents])

    def upper(r):
        p, q = probs(r)
        return _cdf(q, p, n-wins)

    def negative_lower(r):
        p, q = probs(r)
        return -_cdf(p, q, wins)

    estimate = (_root(lambda r: math.fsum(_probability(r, o) for o in opponents), wins)
                if 0 < wins < n else None)
    lower = _root(upper, alpha) if wins else None
    upper_bound = _root(negative_lower, -alpha) if wins < n else None
    return {
        "matches": n, "wins": wins, "losses": n-wins, "win_rate": wins/n,
        "performance_ttr": estimate,
        "estimate_status": "finite" if estimate is not None else
                           ("positive_infinity" if wins == n else "negative_infinity"),
        "confidence_interval": {"level": confidence, "lower": lower, "upper": upper_bound,
                                "method": "exact equal-tailed win-count inversion"},
        "reference_ttr": reference_ttr,
        "difference_to_reference": (estimate-reference_ttr
                                    if estimate is not None and reference_ttr is not None else None),
        "difference_interval": ({"lower": lower-reference_ttr if lower is not None else None,
                                 "upper": upper_bound-reference_ttr if upper_bound is not None else None}
                                if reference_ttr is not None else None),
        "assumption": "Independent singles, constant latent strength, fixed known opponent ratings; "
                      "interval excludes rating measurement error and temporal changes.",
    }


def performance_analysis(opponents, wins, player_ratings, confidence=.95, reference_ttr=None):
    """Compare actual wins with expectations from a fixed or per-match baseline."""
    opponents = _opponents(opponents)
    n = len(opponents)
    _validate_wins(wins, n)
    if type(player_ratings) is int:
        baseline = [_rating(player_ratings)] * n
        baseline_kind = "fixed"
    elif isinstance(player_ratings, (list, tuple)) and len(player_ratings) == n:
        baseline = [_rating(r) for r in player_ratings]
        baseline_kind = "per_match"
    else:
        raise ValueError("Provide one fixed player rating or one rating per singles")
    p, q, lower, upper = _tails(baseline, opponents, wins)
    expected = math.fsum(p)
    variance = math.fsum(a*b for a, b in zip(p, q))
    sd = math.sqrt(variance)
    result = performance_rating(opponents, wins, confidence, reference_ttr)
    result.update({
        "baseline_kind": baseline_kind, "baseline_ratings": baseline,
        "expected_wins": expected, "expected_win_rate": expected/n,
        "wins_above_expectation": wins-expected, "win_count_stddev": sd,
        "standardized_residual": (wins-expected)/sd if sd else None,
        "p_at_least_observed_wins": upper,
        "p_at_most_observed_wins": lower,
        "two_sided_p_value": min(1.0, 2*min(lower, upper)),
        "test_method": "exact Poisson-binomial tails; two-sided = twice smaller inclusive tail, capped at 1",
        "win_probabilities": p,
    })
    return result


def validate_matches(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_MATCHES:
        raise ValueError(f"Expected a JSON array with 1..{MAX_MATCHES} rated singles")
    previous = None
    checked = []
    for row in rows:
        if not isinstance(row, dict) or set(row)-{"opponent_rating", "won", "date", "player_rating"}:
            raise ValueError("Match fields: opponent_rating, won, optional date and player_rating")
        if "opponent_rating" not in row or type(row.get("won")) is not bool:
            raise ValueError("Each match requires opponent_rating and boolean won")
        result = {"opponent_rating": _rating(row["opponent_rating"]), "won": row["won"]}
        if "player_rating" in row:
            result["player_rating"] = _rating(row["player_rating"])
        if "date" in row:
            value = row["date"]
            if not isinstance(value, str):
                raise ValueError("Match dates must be ISO YYYY-MM-DD")
            parsed = date.fromisoformat(value)
            if value != parsed.isoformat():
                raise ValueError("Match dates must be ISO YYYY-MM-DD")
            if previous is not None and parsed < previous:
                raise ValueError("Match rows must be in chronological order, oldest first")
            previous = parsed
            result["date"] = value
        checked.append(result)
    for field in ("date", "player_rating"):
        if any(field in row for row in checked) and not all(field in row for row in checked):
            raise ValueError(f"Provide {field} for all matches or omit it for all")
    return checked


def performance_history(matches, window=20, stride=1, confidence=.95,
                        player_rating=None, reference_ttr=None):
    """Rolling windows of played singles, preserving chronological order."""
    rows = validate_matches(matches)
    _confidence(confidence)
    if type(window) is not int or not 2 <= window <= min(len(rows), MAX_HISTORY_WINDOW):
        raise ValueError(f"Window must be 2..{MAX_HISTORY_WINDOW} and no longer than the history")
    if type(stride) is not int or not 1 <= stride <= window:
        raise ValueError("Stride must be between one and window size")
    if player_rating is not None:
        _rating(player_rating)
        if "player_rating" in rows[0]:
            raise ValueError("Use either per-match player_rating or a fixed --player, not both")
    if reference_ttr is not None:
        _rating(reference_ttr)
    starts = list(range(0, len(rows)-window+1, stride))
    if starts[-1] != len(rows)-window:
        starts.append(len(rows)-window)
    windows = []
    for start in starts:
        end = start+window
        batch = rows[start:end]
        opponents = [row["opponent_rating"] for row in batch]
        wins = sum(row["won"] for row in batch)
        historical = "player_rating" in batch[0]
        baseline = [row["player_rating"] for row in batch] if historical else player_rating
        ref = batch[-1]["player_rating"] if historical else reference_ttr
        if baseline is not None:
            result = performance_analysis(opponents, wins, baseline, confidence, ref)
            # Avoid repeating large per-match arrays in each overlapping window.
            result.pop("baseline_ratings")
            result.pop("win_probabilities")
        else:
            result = performance_rating(opponents, wins, confidence, ref)
        result["start_match"] = start+1
        result["end_match"] = end
        result["reference_kind"] = ("last_pre_match_player_rating" if historical else
                                    ("fixed_reference" if reference_ttr is not None else None))
        if "date" in batch[0]:
            result.update(start_date=batch[0]["date"], end_date=batch[-1]["date"])
        windows.append(result)
    return {"matches": len(rows), "window": window, "stride": stride,
            "confidence": confidence, "windows": windows,
            "latest": windows[-1], "current_reference_ttr": reference_ttr,
            "latest_difference_to_current_reference": (
                windows[-1]["performance_ttr"]-reference_ttr
                if reference_ttr is not None and windows[-1]["performance_ttr"] is not None else None),
            "assumption": "Overlapping windows are dependent; intervals and tests are pointwise, "
                          "not simultaneous or corrected for repeated testing."}
