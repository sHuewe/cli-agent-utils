import io
from contextlib import redirect_stderr, redirect_stdout
from tempfile import TemporaryDirectory
from unittest.mock import patch
import math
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
from simulation import simulate_bundessystem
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
    def assert_recovery(self, payload, path="references/commands.md"):
        self.assertEqual(payload["recovery"]["tool"], "agent__read_skill_resource")
        self.assertEqual(payload["recovery"]["arguments"],
                         {"skill": "table-tennis", "path": path})

    def test_cli_syntax_recovery(self):
        from tt import main
        for argv in (["--name", "Example Club"], ["search-club"],
                     ["search-club", "--name", "Example Club", "--unknown"],
                     ["search-club", "--name", "Example Club", "--page", "bad"]):
            with self.subTest(argv=argv):
                err = io.StringIO()
                with redirect_stderr(err), self.assertRaises(SystemExit) as exc:
                    main(argv)
                self.assertEqual(exc.exception.code, 2)
                self.assert_recovery(json.loads(err.getvalue().splitlines()[0]))
                self.assertIn("usage:", err.getvalue())

    def test_cli_semantic_recovery(self):
        from tt import main
        err = io.StringIO()
        with redirect_stderr(err):
            code = main(["next-matches", "--team", "Example II"])
        self.assertEqual(code, 1)
        payload = json.loads(err.getvalue())
        self.assertIn("club number and association", payload["error"])
        self.assertEqual(payload["request_count"], 0)
        self.assert_recovery(payload)

    def test_cli_csv_recovery(self):
        from tt import main
        with TemporaryDirectory() as directory:
            path = Path(directory) / "matches.csv"
            path.write_text("invalid,header\n1,2\n", encoding="utf-8")
            for command in ("player-analysis", "performance-rating"):
                with self.subTest(command=command):
                    err = io.StringIO()
                    with redirect_stderr(err):
                        code = main([command, "--matches-file", str(path)])
                    self.assertEqual(code, 1)
                    self.assert_recovery(json.loads(err.getvalue()),
                                         "references/context-contract.md")

    def test_cli_api_errors_have_no_usage_recovery(self):
        from tt import main
        for response in ({"data": {}}, HTTPError("https://example.invalid", 429, "", {}, None)):
            with self.subTest(response=response):
                client = MyTTClient(opener=FakeOpener([response]))
                err = io.StringIO()
                with patch("tt.MyTTClient", return_value=client), redirect_stderr(err):
                    code = main(["club-schedule", "--club-number", "12345",
                                 "--association", "WTTV", "--season", "26--27"])
                self.assertEqual(code, 1)
                payload = json.loads(err.getvalue())
                self.assertEqual(payload["request_count"], 1)
                self.assertNotIn("recovery", payload)

    def test_cli_help_and_success_unchanged(self):
        from tt import main
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), self.assertRaises(SystemExit) as exc:
            main(["search-club", "--help"])
        self.assertEqual(exc.exception.code, 0)
        self.assertIn("--name", out.getvalue())
        self.assertEqual(err.getvalue(), "")
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(main(["win-probability", "--player", "1200",
                                   "--opponent", "1300"]), 0)
        self.assertEqual(json.loads(out.getvalue())["command"], "win-probability")
        self.assertEqual(err.getvalue(), "")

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

    def test_win_probability_cli_is_offline(self):
        from tt import parser, dispatch
        client = MyTTClient(opener=FakeOpener([]))
        args = parser().parse_args(["win-probability", "--player", "1200",
                                   "--opponent", "1300", "--rating-kind", "ttr"])
        out = dispatch(args, client)
        self.assertAlmostEqual(out["player_win_probability"], 1/(1+10**(100/150)))
        self.assertAlmostEqual(out["player_win_probability"] + out["opponent_win_probability"], 1)
        self.assertEqual(out["rating_kind"], "ttr")
        self.assertEqual(client.requests, 0)
        self.assertEqual(win_probability(1200, 1200), .5)

    def test_bundessystem_equal_teams_exact_distribution_and_seed(self):
        out = simulate_bundessystem([1200]*4, [1200]*4)
        self.assertEqual(out, simulate_bundessystem([1200]*4, [1200]*4))
        self.assertEqual(out["n"], 100)
        self.assertEqual(out["games_played"], 10)
        self.assertEqual([g["game"] for g in out["games"]],
                         ["DA1-DB1", "DA2-DB2", "A1-B2", "A2-B1", "A3-B4",
                          "A4-B3", "A1-B1", "A2-B2", "A3-B3", "A4-B4"])
        self.assertTrue(all(g["home_win_probability"] == .5 for g in out["games"]))
        self.assertEqual(sum(r["count"] for r in out["outcomes"]), 100)
        self.assertEqual(len(out["outcomes"]), 11)
        self.assertEqual([r["count"] for r in out["outcomes"]],
                         sorted((r["count"] for r in out["outcomes"]), reverse=True))
        for row in out["outcomes"]:
            self.assertEqual(row["home"] + row["away"], 10)
            self.assertEqual(row["mc_probability"], row["count"] / 100)
            self.assertAlmostEqual(row["model_probability"], math.comb(10, row["home"])/1024)
        self.assertEqual(out["most_likely_model_scores"][0], "5:5")
        self.assertAlmostEqual(out["model"]["draw"], 252/1024)
        self.assertAlmostEqual(out["model"]["home_win"], out["model"]["away_win"])
        self.assertAlmostEqual(sum(out["mc"].values()), 1)

    def test_bundessystem_lineup_order_and_doubles(self):
        home, away = [1400, 1100, 1300, 1000], [1200, 1350, 1050, 1250]
        out = simulate_bundessystem(home, away, home_doubles=[1, 4, 2, 3],
                                   away_doubles=[1, 3, 2, 4])
        self.assertEqual(out["home_ratings"], home)
        self.assertEqual(out["games"][0]["home_positions"], [1, 4])
        self.assertEqual(out["games"][0]["home_effective_rating"], 1200)
        self.assertEqual(out["games"][0]["away_effective_rating"], 1125)
        self.assertAlmostEqual(out["games"][0]["home_win_probability"], win_probability(1200, 1125))
        self.assertEqual(out["games"][2]["away_effective_rating"], 1350)
        self.assertAlmostEqual(out["games"][2]["home_win_probability"], win_probability(1400, 1350))
        mirror = simulate_bundessystem(away, home, home_doubles=[1, 3, 2, 4],
                                      away_doubles=[1, 4, 2, 3])
        self.assertAlmostEqual(out["model"]["home_win"], mirror["model"]["away_win"])
        self.assertAlmostEqual(sum(row["model_probability"] for row in out["outcomes"]), 1)

    def test_bundessystem_validation_and_cli(self):
        from tt import parser, dispatch
        client = MyTTClient(opener=FakeOpener([]))
        args = parser().parse_args(["simulate-bundessystem", "--home", "1400", "1300", "1200", "1100",
                                   "--away", "1300", "1200", "1100", "1000",
                                   "--n", "200", "--seed", "42", "--home-doubles", "1", "4", "2", "3",
                                   "--rating-kind", "qttr"])
        out = dispatch(args, client)
        self.assertEqual(out["n"], 200)
        self.assertEqual(out["seed"], 42)
        self.assertEqual(out["rating_kind"], "qttr")
        self.assertEqual(client.requests, 0)
        self.assertGreater(out["model"]["home_win"], out["model"]["away_win"])
        for kwargs in ({"n": 0}, {"n": 100001}, {"seed": -1},
                       {"home_doubles": [1, 1, 3, 4]}, {"away_doubles": [0, 2, 3, 4]}):
            with self.assertRaises(ValueError):
                simulate_bundessystem([1200]*4, [1200]*4, **kwargs)
        with self.assertRaises(ValueError):
            simulate_bundessystem([1200]*3, [1200]*4)
        with self.assertRaises(ValueError):
            simulate_bundessystem([1200, 1200, 1200, -1], [1200]*4)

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

    def test_next_matches_by_id_no_club_lookup(self):
        opener = FakeOpener([{"data": [
            {"opponent_team_id": "4", "date": "2026-12-04T10:00:00Z"},
            {"opponent_team_id": "5", "date": "2026-12-11T18:45:00Z"},
            {"opponent_team_id": "6", "date": "2027-01-09T17:30:00Z"}]}])
        client = MyTTClient(opener=opener)
        result = next_matches(client, None, None, "26--27", team_ids=["3141196"],
                              today=date(2026, 12, 6))
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["own_team"], {"team_id": "3141196", "season": "26/27"})
        self.assertEqual(result[0]["meeting"]["opponent_team_id"], "5")
        self.assertEqual(result[0]["local_date"], "2026-12-11")
        self.assertEqual(client.requests, 1)
        self.assertEqual(urlsplit(opener.calls[0].full_url).path, "/api/ttr/team/schedule")
        self.assertEqual(parse_qs(urlsplit(opener.calls[0].full_url).query),
                         {"teamId": ["3141196"], "season": ["26--27"]})

    def test_next_matches_by_id_multiple_and_date(self):
        opener = FakeOpener([
            {"data": [{"opponent_team_id": "4", "date": "2026-12-07T10:00:00Z"}]},
            {"data": [{"opponent_team_id": "5", "date": "2026-12-07T11:00:00Z"}]}])
        client = MyTTClient(opener=opener)
        result = next_matches(client, None, None, "26--27", day="2026-12-07",
                              team_ids=["2", "3", "2"])
        self.assertEqual(len(result), 2)
        self.assertEqual(client.requests, 2)

    def test_next_matches_cli_by_id_validation(self):
        from tt import parser, dispatch
        client = MyTTClient(opener=FakeOpener([]))
        for argv in (["--team-id", "2"], ["--team-id", "?", "--season", "26--27"],
                     ["--team-id", "2", "--season", "26--27", "--club-number", "1"],
                     ["--team", "Adults II"], ["--team-id", "2", "--season", "26--27",
                                                "--date", "20261207"]):
            with self.assertRaises(ValueError):
                dispatch(parser().parse_args(["next-matches", *argv]), client)
        with self.assertRaises(SystemExit):
            parser().parse_args(["next-matches", "--team-id", "2", "--team", "Adults II"])
        self.assertEqual(client.requests, 0)
        client = MyTTClient(opener=FakeOpener([{"data": []}]))
        args = parser().parse_args(["next-matches", "--team-id", "3141196", "--season", "26--27"])
        self.assertIsNone(args.date)
        self.assertEqual(dispatch(args, client), [])
        self.assertEqual(client.requests, 1)

    def test_group_schedule_detailed_next_match(self):
        from tt import parser, dispatch
        own = "3141196"
        fixtures = [
            {"date": "2026-12-10T18:45:00Z", "team_home_id": "8", "team_away_id": "9"},
            {"date": "2026-12-11T18:45:00Z", "state": "scheduled", "team_home_id": "3108292",
             "team_away_id": own, "team_home": "Opponent", "team_away": "Own",
             "meeting_id": "123", "location": {"label": "Hall", "city": "Example"}},
            {"date": "2027-01-09T17:30:00Z", "team_home_id": own, "team_away_id": "10",
             "team_home": "Own", "team_away": "Other", "meeting_id": "124"}]
        opener = FakeOpener([{"data": {"head_infos": {"play_mode": "Bundessystem"},
            "meetings": [{m["date"][:10]: [m]} for m in fixtures]}}])
        client = MyTTClient(opener=opener)
        result = next_matches(client, None, "WTTV", "26--27", team_ids=[own],
                              group_id="522579", today=date(2026, 12, 6))
        self.assertEqual(len(result), 1)
        self.assertFalse(result[0]["is_home"])
        self.assertEqual(result[0]["opponent_team_id"], "3108292")
        self.assertEqual(result[0]["meeting_id"], "123")
        self.assertEqual(result[0]["location"]["label"], "Hall")
        self.assertEqual(client.requests, 1)
        req = urlsplit(opener.calls[0].full_url)
        self.assertEqual(req.path, "/click-tt/WTTV/26--27/ligen/x/gruppe/522579/spielplan/gesamt")
        self.assertEqual(parse_qs(req.query)["_data"],
                         ["routes/click-tt+/$association+/$season+/$type+/$groupname.gruppe.$urlid+/spielplan.$filter"])
        # Exact-date CLI selection checks the other venue direction.
        args = parser().parse_args(["next-matches", "--team-id", own, "--season", "26--27",
                                   "--association", "WTTV", "--group-id", "522579",
                                   "--date", "2027-01-09"])
        out = dispatch(args, client)
        self.assertTrue(out[0]["is_home"])
        self.assertEqual(out[0]["opponent_team_id"], "10")
        self.assertEqual(client.requests, 1)  # reused in-process request

    def test_club_schedule_flat_and_grouped(self):
        meeting = {"date": "2026-12-11T18:45:00Z", "team_home_id": 2, "team_away_id": "3",
                   "team_home": "Own", "team_away": "Opponent", "meeting_id": "7"}
        for collection in ([meeting], [{"2026-12-11": [meeting]}],
                           {"2026-12-11": [meeting]}):
            client = MyTTClient(opener=FakeOpener([{"data": {"meetings": collection}}]))
            result = next_matches(client, "22610", "WTTV", "26--27",
                                  team_ids=["2"], day="2026-12-11")
            self.assertTrue(result[0]["is_home"])
            self.assertEqual(result[0]["opponent_team_id"], "3")
            self.assertEqual(client.requests, 1)

    def test_unknown_detailed_schema_is_not_empty_schedule(self):
        for data in (None, {}, {"meetings": [{"unexpected": []}]},
                     {"meetings": [{"date": "2026-12-11T18:45:00Z"}]}):
            client = MyTTClient(opener=FakeOpener([{"data": data}]))
            with self.assertRaises(APIError):
                client.group_schedule("WTTV", "26--27", "x", "522579")
            self.assertEqual(client.requests, 1)

    def test_missing_report_fallback(self):
        opener = FakeOpener([
            {"data": {"teampools": [{"team_name": "Example III", "teampool": [
                {"player_id": "NU1", "player_qttr": 1234}]}]}},
            {"data": [{"internal_id": "NU1"}]},
            {"data": {"player_balances": [{"player_id": "NU1", "meetings_count": 4}]}},
            {"data": {"meetings": [{"2025-11-01": [{"meeting_id": "8", "date": "2025-11-01T10:00:00Z",
                                     "team_home_id": "2", "team_away_id": "3",
                                     "matches_won": "6", "matches_lost": "4"}]}]}},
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
