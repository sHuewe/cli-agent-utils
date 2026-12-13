"""Offline four-player Bundessystem forecasts (DTTB WO E 6.3.1).

Ratings are fixed pre-match inputs. Singles use the TTR formula; doubles
use a heuristic based on the arithmetic mean of the pair's ratings.
"""
from collections import Counter
import math
import random

from ttr import _rating, win_probability

# DTTB WO E 6.3.1, full ten-game variant. Positions are 1-based.
SINGLES = ((1, 2), (2, 1), (3, 4), (4, 3),
           (1, 1), (2, 2), (3, 3), (4, 4))
DEFAULT_DOUBLES = (1, 2, 3, 4)


def _lineup(values):
    if not isinstance(values, (tuple, list)) or len(values) != 4:
        raise ValueError("Provide four ratings in actual singles lineup order")
    return [_rating(value) for value in values]


def _pairs(positions):
    if (not isinstance(positions, (list, tuple)) or len(positions) != 4
            or any(type(p) is not int for p in positions)
            or set(positions) != {1, 2, 3, 4}):
        raise ValueError("Doubles must be a permutation of positions 1..4 (D1 pair, then D2 pair)")
    return [list(positions[:2]), list(positions[2:])]


def _distribution(probabilities):
    """Exact Poisson-binomial probabilities, conditional on independence."""
    mass = [1.0]
    for p in probabilities:
        following = [0.0] * (len(mass) + 1)
        for wins, value in enumerate(mass):
            following[wins] += value * (1 - p)
            following[wins + 1] += value * p
        mass = following
    return mass


def simulate_bundessystem(home, away, n=100, seed=0,
                          home_doubles=DEFAULT_DOUBLES, away_doubles=DEFAULT_DOUBLES):
    """Simulate all ten games independently, regardless of the interim score."""
    home, away = _lineup(home), _lineup(away)
    if type(n) is not int or not 1 <= n <= 100_000:
        raise ValueError("n must be an integer in 1..100000")
    if type(seed) is not int or not 0 <= seed <= 2**64 - 1:
        raise ValueError("Seed must be an integer in 0..2**64-1")
    hp, ap = _pairs(home_doubles), _pairs(away_doubles)
    games = []
    for i, (h, a) in enumerate(zip(hp, ap), 1):
        # Difference of pair means: no intermediate rating rounding.
        hr = math.fsum(home[j-1] for j in h) / 2
        ar = math.fsum(away[j-1] for j in a) / 2
        p = 1 / (1 + 10 ** ((ar - hr) / 150))
        games.append({"game": f"DA{i}-DB{i}", "kind": "doubles",
                      "home_positions": h, "away_positions": a,
                      "home_effective_rating": hr, "away_effective_rating": ar,
                      "home_win_probability": p})
    for h, a in SINGLES:
        games.append({"game": f"A{h}-B{a}", "kind": "singles",
                      "home_positions": [h], "away_positions": [a],
                      "home_effective_rating": home[h-1],
                      "away_effective_rating": away[a-1],
                      "home_win_probability": win_probability(home[h-1], away[a-1])})
    probabilities = [g["home_win_probability"] for g in games]
    rng = random.Random(seed)
    counts = Counter(sum(rng.random() < p for p in probabilities) for _ in range(n))
    exact = _distribution(probabilities)
    outcomes = [{"home": h, "away": 10-h, "score": f"{h}:{10-h}",
                 "count": counts[h], "mc_probability": counts[h] / n,
                 "model_probability": exact[h]} for h in range(11)]
    # Ranked by simulated frequency; exact probability and home score break ties.
    outcomes.sort(key=lambda row: (-row["count"], -row["model_probability"], -row["home"]))
    model_order = sorted(outcomes, key=lambda row: (-row["model_probability"], -row["home"]))
    return {
        "system": "bundessystem", "games_played": 10, "n": n, "seed": seed,
        "home_ratings": home, "away_ratings": away,
        "home_doubles": hp, "away_doubles": ap, "games": games,
        "outcomes": outcomes,
        "most_likely_model_scores": [row["score"] for row in model_order[:3]],
        "mc": {"home_win": sum(counts[h] for h in range(6, 11)) / n,
               "draw": counts[5] / n,
               "away_win": sum(counts[h] for h in range(5)) / n},
        "model": {"home_win": math.fsum(exact[6:]), "draw": exact[5],
                  "away_win": math.fsum(exact[:5]),
                  "expected_home_games": math.fsum(probabilities),
                  "expected_away_games": 10 - math.fsum(probabilities)},
        "assumptions": [
            "All ten games are played, even after the sixth win.",
            "Independent games, fixed pre-match ratings, no home advantage or form adjustments.",
            "Doubles probabilities are estimates using pair mean TTR, not official doubles ratings.",
            "Monte Carlo frequencies have sampling error; model_probability is exact only under these assumptions.",
        ],
    }
