import io
import json
from pathlib import Path
import sys
import unittest
from datetime import date
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from mytt_client import MyTTClient, APIError, MissingMeeting
from ttr import calculate, scenarios, win_probability
from analysis import analyze_team, next_matches, select_pool, summarize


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

    def test_next_matches_timezone(self):
        opener = FakeOpener([{"data": [{"season": "26/27", "team_id": "2", "team_name": "Adults II"}]},
                             {"data": [{"opponent_team_id": "3", "date": "2026-12-06T23:30:00Z"}]}])
        c = MyTTClient(opener=opener)
        result = next_matches(c, "1", "WTTV", "26--27", ["Adults II"],
                              "2026-12-07", today=date(2026, 12, 6))
        self.assertEqual(result[0]["meeting"]["opponent_team_id"], "3")

    def test_next_matches_skips_completed_fixture_today(self):
        def client():
            return MyTTClient(opener=FakeOpener([
                {"data": [{"season": "26/27", "team_id": "2", "team_name": "Adults II"}]},
                {"data": [
                    {"opponent_team_id": "3", "date": "2026-12-06T10:00:00Z", "state": "done"},
                    {"opponent_team_id": "4", "date": "2026-12-07T10:00:00Z", "state": "scheduled"},
                ]}]))
        result = next_matches(client(), "1", "WTTV", "26--27", ["Adults II"],
                              today=date(2026, 12, 6))
        self.assertEqual([r["meeting"]["opponent_team_id"] for r in result], ["4"])
        # Explicit date lookup also serves historical queries.
        result = next_matches(client(), "1", "WTTV", "26--27", ["Adults II"],
                              "2026-12-06", today=date(2026, 12, 6))
        self.assertEqual([r["meeting"]["opponent_team_id"] for r in result], ["3"])

    def test_multiple_explicit_teams(self):
        opener = FakeOpener([{"data": [
            {"season": "26/27", "team_id": "2", "team_name": "Adults II"},
            {"season": "26/27", "team_id": "3", "team_name": "Adults III"}]},
            {"data": [{"opponent_team_id": "4", "date": "2026-12-07T10:00:00Z"}]},
            {"data": [{"opponent_team_id": "5", "date": "2026-12-07T11:00:00Z"}]}])
        c = MyTTClient(opener=opener)
        result = next_matches(c, "1", "WTTV", "26--27", ["Adults II", "Adults III"],
                              "2026-12-07")
        self.assertEqual(len(result), 2)
        self.assertEqual(c.requests, 3)

    def test_missing_report_fallback(self):
        opener = FakeOpener([
            {"data": {"teampools": [{"team_name": "Example III", "teampool": [
                {"player_id": "NU1", "player_qttr": 1234}]}]}},
            {"data": [{"internal_id": "NU1"}]},
            {"data": {"player_balances": [{"player_id": "NU1", "meetings_count": 4}]}},
            {"data": {"schedule": [{"meeting_id": "8", "date": "2025-11-01T10:00:00Z",
                                     "matches_won": "6", "matches_lost": "4"}]}},
            {"data": None}])
        c = MyTTClient(opener=opener)
        out = analyze_team(c, "WTTV", "25--26", "League", "5", "2", "Example III", "vr", 5, 4)
        self.assertEqual(out["missing_report_ids"], ["8"])
        self.assertEqual(out["usable_reports"], 0)
        self.assertEqual(out["candidates"][0]["season_appearances"], 4)
        self.assertIsNone(out["average_qttr"])

    def test_cli_explicit_fixture_args(self):
        from tt import parser
        args = parser().parse_args(["next-matches", "--club-number", "1",
            "--association", "WTTV", "--team", "Adults II", "--team", "Adults III"])
        self.assertEqual(args.team, ["Adults II", "Adults III"])
        self.assertFalse(hasattr(args, "profile"))

    def test_cli_roster_rating_kind(self):
        from tt import parser, dispatch
        args = parser().parse_args(["team-roster", "--association", "WTTV", "--season", "26--27",
            "--league", "League", "--group-id", "5", "--half", "vr", "--team-name", "Example III"])
        c = MyTTClient(opener=FakeOpener([{"data": {"teampools": [
            {"team_name": "Example III", "teampool": [{"player_qttr": 1234}]}]}}]))
        self.assertEqual(dispatch(args, c)["rating_kind"], "qttr")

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
