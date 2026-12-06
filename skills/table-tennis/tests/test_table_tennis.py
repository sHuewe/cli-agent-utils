import io
import json
from pathlib import Path
import sys
import unittest
from datetime import date
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from mytt_client import MyTTClient, APIError
from ttr import calculate, scenarios, win_probability
from analysis import next_matches, select_pool, summarize


class FakeOpener:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def open(self, request, timeout):
        self.calls.append(request)
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return io.BytesIO(json.dumps(response).encode())


class TestSkill(unittest.TestCase):
    def test_ttr(self):
        self.assertAlmostEqual(win_probability(1200, 1350), 1/11)
        self.assertEqual(calculate(1200, [1200, 1200], 2)["delta"], 16)
        self.assertEqual(calculate(1200, [1250, 1300], 1)["delta"], 8)
        out = scenarios(1200, [1200, 1200], target=1210)
        self.assertEqual(out["min_wins_for_target"], 2)
        self.assertAlmostEqual(sum(r["probability"] for r in out["scenarios"]), 1)
        self.assertEqual([r["probability"] for r in out["scenarios"]], [.25, .5, .25])
        with self.assertRaises(ValueError):
            calculate(1200, [1200], 2)

    def test_routes_and_cache(self):
        opener = FakeOpener([{"results": [{"clubnr": "1", "clubname": "Example"}]},
                             {"data": [{"season": "26/27", "team_id": "2"}, {"season": "25/26"}]},
                             {"data": {"teampools": [{"team_name": "Example III", "teampool": [
                                 {"player_id": "NU1", "player_qttr": 1234}]}]}}])
        c = MyTTClient(opener=opener)
        self.assertEqual(c.search("clubs", "Example")["results"][0]["clubnr"], "1")
        self.assertEqual(parse_qs(opener.calls[0].data.decode())["query"], ["Example"])
        self.assertEqual(c.teams("1", "WTTV", "26--27")[0]["team_id"], "2")
        c.teams("1", "WTTV", "26--27")
        roster = c.roster("WTTV", "26--27", "League", "5", "vr")
        self.assertEqual(select_pool(roster, "Example III")["teampool"][0]["player_qttr"], 1234)
        self.assertEqual(c.requests, 3)
        self.assertEqual(len(c.sources), 3)
        self.assertEqual(parse_qs(urlsplit(opener.calls[-1].full_url).query)["_data"],
                         ["routes/click-tt+/$association+/$season+/$type+/$groupname.gruppe.$urlid+/mannschaftsmeldungen.$filter"])

    def test_errors(self):
        c = MyTTClient(opener=FakeOpener([{"data": [], "error": "Not authorized"}]))
        with self.assertRaises(APIError):
            c.team_players("1")
        c = MyTTClient(opener=FakeOpener([HTTPError("https://www.mytischtennis.de", 429, "", {}, None)]))
        with self.assertRaisesRegex(APIError, "rate limit"):
            c.team_players("1")
        c = MyTTClient(budget=1, opener=FakeOpener([{"data": []}]))
        c.team_players("1")
        with self.assertRaisesRegex(APIError, "budget"):
            c.team_players("2")

    def test_profile_and_timezone(self):
        opener = FakeOpener([{"data": [{"season": "26/27", "team_id": "2", "team_name": "Adults II"}]},
                             {"data": [{"opponent_team_id": "3", "date": "2026-12-06T23:30:00Z"}]}])
        c = MyTTClient(opener=opener)
        result = next_matches(c, {"club_number": "1", "association": "WTTV", "default_team": "Adults II"},
                              "26--27", "2026-12-07", today=date(2026, 12, 6))
        self.assertEqual(result[0]["meeting"]["opponent_team_id"], "3")

    def test_lineup(self):
        pool = {"team_name": "Example III", "teampool": [
            {"player_id": "NU1", "player_qttr": 1300, "player_rank": 1},
            {"player_id": "NU2", "player_qttr": 1200, "player_rank": 2}]}
        report = {"is_completed": True, "team_home": "Example III", "team_guest": "Other",
                  "match": [{"mm_player11": {"person_id": "NU1"}, "mm_player21": {"person_id": "NU9"}},
                            {"mm_player11": {"person_id": "NU1"}},
                            {"mm_player11": {"person_id": "NU3"}}]}
        result = summarize(pool, [], [report], "2", "Example III", 1, 2)
        self.assertEqual(result["usable_reports"], 1)
        self.assertEqual(result["likely_players"][0]["recent_appearances"], 1)
        self.assertEqual({p["player_id"] for p in result["likely_players"]}, {"NU1", "NU3"})
        self.assertIsNone(result["average_qttr"])


if __name__ == "__main__":
    unittest.main()
