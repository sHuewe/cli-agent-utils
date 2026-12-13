import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from performance import performance_rating, performance_analysis, performance_history, validate_matches
from tt import parser, dispatch
from mytt_client import MyTTClient


class NoNetwork:
    def open(self, *args, **kwargs):
        raise AssertionError("Performance commands must not call network")


class TestPerformance(unittest.TestCase):
    def test_equal_ratings_and_exact_interval(self):
        out = performance_rating([1200]*10, 5, reference_ttr=1200)
        self.assertAlmostEqual(out["performance_ttr"], 1200, places=4)
        self.assertAlmostEqual(out["difference_to_reference"], 0, places=4)
        ci = out["confidence_interval"]
        self.assertAlmostEqual(ci["lower"]+ci["upper"], 2400, places=4)
        # Exact Clopper-Pearson interval for five successes in ten trials.
        p_low = .187086028447
        expected = 1200+150*math.log10(p_low/(1-p_low))
        self.assertAlmostEqual(ci["lower"], expected, places=4)

    def test_all_wins_losses_and_one_match(self):
        for wins, status, missing, finite in ((0, "negative_infinity", "lower", "upper"),
                                             (5, "positive_infinity", "upper", "lower")):
            out = performance_rating([1200]*5, wins)
            self.assertIsNone(out["performance_ttr"])
            self.assertEqual(out["estimate_status"], status)
            self.assertIsNone(out["confidence_interval"][missing])
            self.assertTrue(math.isfinite(out["confidence_interval"][finite]))
            json.dumps(out, allow_nan=False)
        out = performance_rating([1200], 1)
        self.assertAlmostEqual(out["confidence_interval"]["lower"],
                               1200+150*math.log10(.025/.975), places=4)

    def test_unequal_opponents_mle_and_exact_tails(self):
        opp = [1050, 1200, 1350]
        out = performance_analysis(opp, 2, 1200, reference_ttr=1200)
        p = [1/(1+10**((x-1200)/150)) for x in opp]
        upper = p[0]*p[1]*(1-p[2])+p[0]*(1-p[1])*p[2]+(1-p[0])*p[1]*p[2]+math.prod(p)
        lower = 1-math.prod(p)
        self.assertAlmostEqual(out["expected_wins"], sum(p))
        self.assertAlmostEqual(out["p_at_least_observed_wins"], upper)
        self.assertAlmostEqual(out["p_at_most_observed_wins"], lower)
        self.assertAlmostEqual(out["two_sided_p_value"], min(1,2*min(upper,lower)))
        self.assertAlmostEqual(sum(1/(1+10**((x-out["performance_ttr"])/150)) for x in opp), 2, places=6)
        self.assertAlmostEqual(out["wins_above_expectation"], .5)
        self.assertGreater(out["difference_to_reference"], 0)

    def test_history_and_per_match_baseline(self):
        rows = [{"date": f"2026-10-{i+1:02d}", "opponent_rating": 1200,
                 "player_rating": 1190+i*10, "won": bool(i%2)} for i in range(7)]
        out = performance_history(rows, window=3, stride=3, reference_ttr=1300)
        self.assertEqual([x["end_match"] for x in out["windows"]], [3, 6, 7])
        self.assertEqual(out["latest"]["reference_ttr"], 1250)
        self.assertEqual(out["latest"]["reference_kind"], "last_pre_match_player_rating")
        self.assertEqual(out["latest"]["end_date"], "2026-10-07")
        self.assertAlmostEqual(out["latest"]["expected_wins"],
                               sum(1/(1+10**((1200-x)/150)) for x in (1230,1240,1250)))
        self.assertAlmostEqual(out["latest_difference_to_current_reference"],
                               out["latest"]["performance_ttr"]-1300)
        self.assertNotIn("win_probabilities", out["latest"])

    def test_cli_and_input_validation(self):
        client = MyTTClient(opener=NoNetwork())
        args = parser().parse_args(["performance-analysis", "--opponents", "1200", "1200",
                                   "--wins", "1", "--player", "1200", "--rating-kind", "qttr"])
        out = dispatch(args, client)
        self.assertEqual(out["rating_kind"], "qttr")
        self.assertEqual(out["baseline_kind"], "fixed")
        self.assertEqual(out["reference_ttr"], 1200)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"matches.json"
            path.write_text(json.dumps([{"opponent_rating": 1200, "won": True},
                                        {"opponent_rating": 1200, "won": False}]), encoding="utf-8")
            args = parser().parse_args(["performance-history", "--matches-file", str(path),
                                       "--window", "2"])
            out = dispatch(args, client)
            self.assertAlmostEqual(out["latest"]["performance_ttr"], 1200, places=4)
        self.assertEqual(client.requests, 0)
        for opponents, wins in (([], 0), ([1200], 2), ([1200]*201, 1), ([True], 1)):
            with self.assertRaises(ValueError):
                performance_rating(opponents, wins)
        for rows in ([{"opponent_rating":1200,"won":1}],
                     [{"opponent_rating":1200,"won":True,"date":"2026-10-02"},
                      {"opponent_rating":1200,"won":False,"date":"2026-10-01"}],
                     [{"opponent_rating":1200,"won":True,"player_rating":1200},
                      {"opponent_rating":1200,"won":False}]):
            with self.assertRaises(ValueError):
                validate_matches(rows)


if __name__ == "__main__":
    unittest.main()
