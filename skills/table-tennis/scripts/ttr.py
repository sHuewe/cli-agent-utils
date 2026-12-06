"""Deterministic event rating calculation, with no network or dependencies."""
import math


def _rating(value):
    if type(value) is not int or not 0 <= value <= 4000:
        raise ValueError("Rating must be an integer in 0..4000")
    return value


def win_probability(player, opponent):
    return 1 / (1 + 10 ** ((_rating(opponent) - _rating(player)) / 150))


def _event(player, opponents, k):
    _rating(player)
    if type(k) is not int or k not in range(16, 33, 4):
        raise ValueError("K must be 16, 20, 24, 28 or 32")
    if not 1 <= len(opponents) <= 100:
        raise ValueError("Provide 1..100 rated singles in one event")
    return [win_probability(player, x) for x in opponents]


def _change(player, wins, expected, k):
    delta = (wins - expected) * k
    rounded = math.floor(delta + 0.5) if delta >= 0 else math.ceil(delta - 0.5)
    return {"wins": wins, "delta": rounded, "new_rating": player + rounded}


def calculate(player, opponents, wins, k=16):
    probabilities = _event(player, opponents, k)
    if type(wins) is not int or not 0 <= wins <= len(opponents):
        raise ValueError("Wins must be between zero and number of singles")
    expected = math.fsum(probabilities)
    return {"rating": player, "opponents": opponents, "k": k, "expected_wins": expected,
            "win_probabilities": probabilities, **_change(player, wins, expected, k)}


def scenarios(player, opponents, k=16, target=None):
    probabilities = _event(player, opponents, k)
    expected = math.fsum(probabilities)
    distribution = [1.0]
    for p in probabilities:
        following = [0.0] * (len(distribution) + 1)
        for wins, mass in enumerate(distribution):
            following[wins] += mass * (1 - p)
            following[wins + 1] += mass * p
        distribution = following
    outcomes = [{**_change(player, wins, expected, k), "losses": len(opponents)-wins,
                 "probability": mass} for wins, mass in enumerate(distribution)]
    return {"rating": player, "opponents": opponents, "k": k, "expected_wins": expected,
            "win_probabilities": probabilities, "scenarios": outcomes,
            "probability_assumption": "independent singles, fixed pre-event ratings",
            **({"target": _rating(target), "min_wins_for_target": next(
                (r["wins"] for r in outcomes if r["new_rating"] >= target), None)} if target is not None else {})}
