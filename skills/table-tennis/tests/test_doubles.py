import io
import json
from datetime import date
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from doubles import analyze_doubles, summarize_doubles
from mytt_client import MyTTClient, APIError
from tt import parser, dispatch


class FakeOpener:
    def __init__(self, responses):
        self.responses = iter(responses)
    def open(self, request, timeout):
        return io.BytesIO(json.dumps(next(self.responses)).encode())


def player(pid):
    return {"person_id": pid, "firstname": pid, "lastname": "Example"}


def game(home=("NU1", "NU2"), away=("NU3", "NU4"), score=(3, 1), **extra):
    return {"game_type": "double", "match_name": "D1-D1",
            "mm_player11": player(home[0]), "mm_player12": player(home[1]),
            "mm_player21": player(away[0]), "mm_player22": player(away[1]),
            "sets_home": score[0], "sets_guest": score[1], **extra}


def report(home, away, games):
    return {"is_completed": True, "team_home_id": home, "team_guest_id": away, "match": games}


class TestDoubles(unittest.TestCase):
    def test_pair_identity_and_home_away(self):
        first = report("2", "3", [game(), {**game(), "game_type": "single"}])
        second = report("3", "2", [game(("NU3", "NU4"), ("NU2", "NU1"), (3, 2))])
        result = summarize_doubles([("7", first, None), ("8", second, None),
                                    ("8", second, None)], "2")
        self.assertEqual(result["usable_reports"], 2)
        self.assertEqual(result["doubles_played"], 2)
        pair = result["pairs"][0]
        self.assertEqual([p["player_id"] for p in pair["players"]], ["NU1", "NU2"])
        self.assertEqual((pair["played"], pair["wins"], pair["losses"], pair["win_rate"]), (2, 1, 1, .5))
        self.assertEqual((pair["sets_won"], pair["sets_lost"]), (5, 4))
        self.assertEqual([m["is_home"] for m in pair["matches"]], [True, False])

    def test_invalid_or_unplayed_results(self):
        games = [game(score=(0, 0)), game(is_walkover=True),
                 {**game(), "mm_player12": None}, {**game(), "game_type": None},
                 game(score=(3, 3)), game()]
        result = summarize_doubles([("7", report("2", "3", games), None),
                                    ("8", report("3", "4", [game()]), None),
                                    ("9", {**report("2", "3", [game()]), "is_completed": False}, None)],
                                   "2")
        self.assertEqual(result["doubles_played"], 1)
        self.assertEqual(result["excluded_games"], {"incomplete_or_invalid_score": 2,
                        "walkover": 1, "missing_or_conflicting_player_ids": 1, "unknown_game_type": 1})
        self.assertEqual(len(result["skipped_reports"]), 2)

    def test_schedule_selection_and_missing_report(self):
        def fixture(mid, day, state, home="2", away="3"):
            return {"meeting_id": mid, "date": day+"T19:00:00Z", "state": state,
                    "team_home_id": home, "team_away_id": away, "team_home": "Own",
                    "team_away": "Opponent"}
        fixtures = [fixture("7", "2026-11-01", "done"),
                    fixture("8", "2026-12-01", "done"),
                    fixture("9", "2026-12-06", "scheduled"),
                    fixture("10", "2026-12-01", "done", "4", "5")]
        client = MyTTClient(opener=FakeOpener([{"data": {"meetings": fixtures}},
            {"data": None}, {"data": {"is_completed": True, "match": [game()]}}]))
        result = analyze_doubles(client, "WTTV", "26--27", None, "5", "2",
                                 today=date(2026, 12, 6), limit=2)
        self.assertEqual(result["meeting_ids"], ["8", "7"])
        self.assertEqual(result["missing_report_ids"], ["8"])
        self.assertEqual(result["pairs"][0]["matches"][0]["date"], "2026-11-01")
        self.assertEqual(client.requests, 3)

    def test_explicit_report_mode_and_exact_name(self):
        client = MyTTClient(opener=FakeOpener([{"data": {"is_completed": True,
            "team_home": "Example III", "team_guest": "Other", "match": [game()]}}]))
        args = parser().parse_args(["doubles-analysis", "--team-id", "2",
            "--team-name", "Example III", "--meeting-id", "7", "--meeting-id", "7"])
        result = dispatch(args, client)
        self.assertEqual(result["pairs"][0]["wins"], 1)
        self.assertEqual(client.requests, 1)

    def test_budget_and_invalid_scope(self):
        client = MyTTClient(opener=FakeOpener([]))
        for args in (["--last-matches", "20"], ["--meeting-id", "7", "--group-id", "5"],
                     ["--meeting-id", "?"]):
            with self.assertRaises(ValueError):
                dispatch(parser().parse_args(["doubles-analysis", "--team-id", "2", *args]), client)
        self.assertEqual(client.requests, 0)


if __name__ == "__main__":
    unittest.main()
