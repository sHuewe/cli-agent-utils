import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from player_performance import read_match_csv, player_analysis, team_compare
from tt import parser, dispatch
from mytt_client import MyTTClient


class NoNetwork:
    def open(self, *args, **kwargs):
        raise AssertionError("Unexpected network request")


class PlayerAnalysisTest(unittest.TestCase):
    def test_csv_cli_and_separate_current_baseline(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "player-001.csv"
            path.write_text(
                "Datum,Mannschaft,Spieler,TTR_Gegner,Ergebnis,TTR_INITIAL\n"
                "2026-10-03,league-001,opponent-001,1200,3:0,1195\n"
                "2026-10-01,,opponent-002,1250,1:3,1180\n"
                "2026-10-01,,opponent-003,1150,3:2,1180\n",
                encoding="utf-8-sig",
            )
            ratings = Path(temp) / "ratings.csv"
            ratings.write_text("player_id,ttr,date,player_name,club\n"
                               "player-001,1203,2026-10-04,Example Player,Example Club\n", encoding="utf-8")
            client = MyTTClient(opener=NoNetwork())
            out = dispatch(parser().parse_args([
                "player-analysis", "--matches-file", str(path),
                "--player-id", "player-001", "--ratings-file", str(ratings),
                "--windows", "2", "10", "--k", "16", "--rating-kind", "ttr",
            ]), client)
            self.assertEqual(out["reference_ttr"], 1203)
            self.assertEqual(out["player_name"], "Example Player")
            self.assertEqual(out["club"], "Example Club")
            self.assertEqual(out["start_date"], "2026-10-01")
            self.assertEqual(out["all_singles"]["fit"]["wins"], 2)
            self.assertEqual(out["league_singles"]["fit"]["matches"], 1)
            self.assertEqual(out["history"][1]["status"], "insufficient_matches")
            self.assertEqual(out["all_singles"]["historical_baseline"]["baseline_kind"], "per_match")
            self.assertEqual(out["all_singles"]["current_baseline"]["baseline_kind"], "fixed")
            self.assertEqual(len(out["all_singles"]["confidence_intervals"]), 5)
            self.assertEqual(out["ttr_chain"]["k_assumption"], 16)
            self.assertEqual(client.requests, 0)
            json.dumps(out, allow_nan=False)
            for bad in ("Datum,TTR_Gegner,Ergebnis,TTR_INITIAL\n2026-10-01,1200,3:3,1195\n",
                        "Datum,TTR_Gegner,Ergebnis,TTR_INITIAL\n2026-10-01,1200,3:1,\n",
                        "Datum,TTR_Gegner,Ergebnis,TTR_INITIAL\n2026-10-01,1200,3:1,1195,extra\n"):
                path.write_text(bad, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "CSV line 2"):
                    read_match_csv(path)

    def test_exact_conditional_comparison(self):
        def analysis(identity, wins):
            rows = [{"date": "2026-10-01", "player_rating": 1200, "opponent_rating": 1200,
                     "won": i < wins} for i in range(10)]
            return {"command": "player-analysis",
                    "data": player_analysis(rows, identity, 1200, windows=(10,))}
        a, b = analysis("player-001", 7), analysis("player-002", 3)
        out = team_compare({"iterations": [{"id": "a", "output": a}, {"id": "b", "output": b}]})
        pair = out["pairs"][0]
        # With equal opponents, condition on total wins: hypergeometric tails.
        expected = 2*sum(math.comb(10,k)*math.comb(10,10-k) for k in range(7,11))/math.comb(20,10)
        self.assertAlmostEqual(pair["p_value"], expected)
        self.assertAlmostEqual(pair["holm_adjusted_p_value"], expected)
        self.assertGreater(pair["difference_ttr_a_minus_b"], 0)
        self.assertLess(pair["confidence_interval"]["lower"], 0)
        self.assertEqual(len(out["player_summaries"]), 2)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            team_compare([a,a])
        extreme = team_compare([analysis("player-003", 10), analysis("player-004", 0)])["pairs"][0]
        self.assertEqual(extreme["estimate_status"], "positive_infinity")
        self.assertIsNone(extreme["confidence_interval"]["upper"])
        no_info = team_compare([analysis("player-003", 10), analysis("player-004", 10)])["pairs"][0]
        self.assertEqual(no_info["estimate_status"], "unidentified")
        self.assertAlmostEqual(no_info["p_value"], 1)


if __name__ == "__main__":
    unittest.main()
