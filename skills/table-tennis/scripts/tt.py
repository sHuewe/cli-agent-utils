"""CLI entry point. JSON output; Python 3.11+ standard library only."""
import argparse
import csv
from datetime import datetime
import json
from pathlib import Path
import sys
from zoneinfo import ZoneInfo
from analysis import analyze_team, next_matches, select_pool
from doubles import analyze_doubles
from mytt_client import APIError, MyTTClient
from ttr import calculate, scenarios, win_probability
from simulation import simulate_bundessystem
from performance import (performance_rating, performance_analysis,
                         performance_history)
from player_performance import (read_matches, read_match_csv, player_analysis, current_rating,
                                team_compare, player_id)
from performance_report import render_report, assemble_report, read_text

def resource_recovery(path="references/commands.md"):
    """Static skill guidance only; never derive instructions from API data."""
    return {
        "instruction": ("Lies diese Skill-Ressource vor dem nächsten Versuch. "
                        "Rate keine Argumente. Sende den vollständigen korrigierten Tool-Aufruf "
                        "mit Unterkommando und allen erforderlichen Argumenten."),
        "tool": "agent__read_skill_resource",
        "arguments": {"skill": "table-tennis", "path": path},
    }


class SkillArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        # Put the recovery hint first, before potentially long argparse usage.
        print(json.dumps({"error": message, "recovery": resource_recovery()},
                         ensure_ascii=False), file=sys.stderr)
        self.print_usage(sys.stderr)
        self.exit(2)


class ContextInputError(ValueError):
    """Invalid caller-provided CSV content or identity mapping."""


def read_context_csv(reader, *args):
    try:
        return reader(*args)
    except (ValueError, csv.Error) as exc:
        raise ContextInputError(str(exc)) from exc


def current_season():
    now = datetime.now(ZoneInfo("Europe/Berlin"))
    year = now.year if now.month >= 7 else now.year - 1
    return f"{year%100:02d}--{(year+1)%100:02d}"


def group_args(p):
    p.add_argument("--association", required=True)
    p.add_argument("--season", default=current_season())
    p.add_argument("--league", required=True, help="League name or URL slug")
    p.add_argument("--group-id", required=True)


def team_args(p):
    group_args(p)
    p.add_argument("--team-id", required=True)
    p.add_argument("--team-name", required=True)


def parser():
    p = SkillArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, help="Optional JSON artifact path, e.g. /output/result.json")
    sub = p.add_subparsers(dest="command", required=True)
    for command in ("search-club", "search-player"):
        q = sub.add_parser(command)
        q.add_argument("--name", required=True)
        q.add_argument("--page", type=int, default=1)
    q = sub.add_parser("club-teams")
    q.add_argument("--club-number", required=True)
    q.add_argument("--association", required=True)
    q.add_argument("--season", default=current_season())
    q = sub.add_parser("group-schedule")
    group_args(q)
    q.add_argument("--half", default="gesamt", choices=["gesamt", "vr", "rr"])
    q = sub.add_parser("club-schedule")
    q.add_argument("--club-number", required=True)
    q.add_argument("--association", required=True)
    q.add_argument("--season", default=current_season())
    q.add_argument("--club-slug", default="x")
    q = sub.add_parser("team-players")
    q.add_argument("--team-id", required=True)
    q = sub.add_parser("team-schedule")
    q.add_argument("--team-id", required=True)
    q.add_argument("--season", default=current_season())
    for command in ("group-roster", "team-roster"):
        q = sub.add_parser(command)
        group_args(q)
        q.add_argument("--half", required=True, choices=["vr", "rr"])
        if command == "team-roster":
            q.add_argument("--team-name", required=True)
    for command in ("team-results", "team-statistics"):
        q = sub.add_parser(command)
        team_args(q)
        q.add_argument("--half", default="gesamt", choices=["gesamt", "vr", "rr"])
    q = sub.add_parser("league-table")
    q.add_argument("--association", required=True)
    q.add_argument("--group-id", required=True)
    q = sub.add_parser("match-report")
    q.add_argument("--meeting-id", required=True)
    q = sub.add_parser("next-matches")
    q.add_argument("--club-number", help="For exact names or detailed club schedule with IDs")
    q.add_argument("--association", help="Required for exact names or detailed group/club schedule")
    q.add_argument("--group-id", help="Detailed group schedule; selected IDs must belong to this group")
    q.add_argument("--league", help="Verified league slug; defaults to documented x for group schedule")
    q.add_argument("--club-slug", help="Optional verified club URL slug for detailed club schedule")
    selection = q.add_mutually_exclusive_group(required=True)
    selection.add_argument("--team", action="append", help="Exact club-teams team_name; repeat for multiple teams")
    selection.add_argument("--team-id", action="append", help="Verified season-specific team ID; repeat for multiple teams")
    q.add_argument("--season", help="Required for team IDs; defaults to current season for exact names")
    q.add_argument("--date", help="Filter to exactly this local date YYYY-MM-DD; OMIT for next upcoming match")
    q = sub.add_parser("doubles-analysis", help="Historical results for actual doubles pairs")
    q.add_argument("--team-id", required=True)
    q.add_argument("--team-name", help="Exact report team name, used only if report IDs are absent")
    q.add_argument("--association")
    q.add_argument("--season")
    q.add_argument("--league", help="Verified league slug; defaults to x")
    q.add_argument("--group-id")
    q.add_argument("--half", default="gesamt", choices=["gesamt", "vr", "rr"])
    q.add_argument("--last-matches", type=int, default=10, help="1..19 completed meetings")
    q.add_argument("--meeting-id", action="append", help="Alternative: repeat verified meeting IDs")
    q = sub.add_parser("team-analysis")
    team_args(q)
    q.add_argument("--half", required=True, choices=["vr", "rr"])
    q.add_argument("--last-matches", type=int, default=5)
    q.add_argument("--squad-size", type=int, required=True, choices=[2, 3, 4, 6])
    for command in ("ttr-calculate", "ttr-scenarios"):
        q = sub.add_parser(command)
        q.add_argument("--player", required=True, type=int)
        q.add_argument("--opponents", required=True, nargs="+", type=int)
        q.add_argument("--k", default=16, type=int)
        q.add_argument("--rating-kind", choices=["ttr", "qttr", "estimate"], default="estimate")
        if command == "ttr-calculate":
            q.add_argument("--wins", required=True, type=int)
        else:
            q.add_argument("--target", type=int)
    q = sub.add_parser("win-probability", help="Offline TTR singles win probability")
    q.add_argument("--player", required=True, type=int)
    q.add_argument("--opponent", required=True, type=int)
    q.add_argument("--rating-kind", choices=["ttr", "qttr", "estimate"], default="estimate")
    q = sub.add_parser("simulate-bundessystem", help="Simulate all ten games in a four-player team match")
    q.add_argument("--home", required=True, nargs=4, type=int, help="Four TTRs in lineup order")
    q.add_argument("--away", required=True, nargs=4, type=int, help="Four TTRs in lineup order")
    q.add_argument("--n", type=int, default=100)
    q.add_argument("--seed", type=int, default=0)
    q.add_argument("--home-doubles", nargs=4, type=int, default=[1, 2, 3, 4],
                   help="Positions of D1 pair then D2 pair")
    q.add_argument("--away-doubles", nargs=4, type=int, default=[1, 2, 3, 4],
                   help="Positions of D1 pair then D2 pair")
    q.add_argument("--rating-kind", choices=["ttr", "qttr", "estimate"], default="estimate")
    for command in ("performance-rating", "performance-analysis", "performance-history"):
        q = sub.add_parser(command, help="Offline statistical analysis of rated singles")
        source = q.add_mutually_exclusive_group(required=True)
        source.add_argument("--matches-file", type=Path, help="Chronological JSON array or validated singles CSV")
        if command != "performance-history":
            source.add_argument("--opponents", nargs="+", type=int)
            q.add_argument("--wins", type=int, help="Required with --opponents")
        q.add_argument("--reference-ttr", type=int, help="Current/reference rating for comparison")
        q.add_argument("--confidence", type=float, default=.95)
        q.add_argument("--rating-kind", choices=["ttr", "qttr", "estimate"], default="estimate")
        if command != "performance-rating":
            q.add_argument("--player", type=int, help="Fixed comparison baseline when per-match ratings are unavailable")
        if command == "performance-history":
            q.add_argument("--window", type=int, default=20)
            q.add_argument("--stride", type=int, default=1)
    q = sub.add_parser("player-analysis", help="Complete offline CSV/JSON performance analysis")
    q.add_argument("--matches-file", type=Path, required=True)
    q.add_argument("--player-id", type=player_id)
    reference = q.add_mutually_exclusive_group()
    reference.add_argument("--reference-ttr", type=int)
    reference.add_argument("--ratings-file", type=Path)
    q.add_argument("--reference-date")
    q.add_argument("--windows", nargs="+", type=int, default=[10, 20])
    q.add_argument("--stride", type=int, default=5)
    q.add_argument("--k", type=int, help="Optional explicit K for daily event-chain checks")
    q.add_argument("--rating-kind", choices=["ttr", "qttr", "estimate"], default="estimate")
    q = sub.add_parser("team-compare", help="Direct conditional tests of strength differences")
    q.add_argument("--analyses-file", type=Path, required=True)
    q.add_argument("--confidence", type=float, default=.95)
    q.add_argument("--subset", choices=["all", "league"], default="all")
    q = sub.add_parser("performance-report", help="Render verified team comparison as Markdown")
    q.add_argument("--comparison-file", type=Path, required=True)
    q = sub.add_parser("assemble-report", help="Append interpretation to deterministic Markdown")
    q.add_argument("--tables-file", type=Path, required=True)
    q.add_argument("--interpretation-file", type=Path, required=True)
    return p


def _performance_command(a):
    rows = None
    if a.matches_file is not None:
        rows = (read_context_csv(read_matches, a.matches_file)
                if a.matches_file.suffix.lower() == ".csv" else read_matches(a.matches_file))
        if getattr(a, "wins", None) is not None:
            raise ValueError("--wins is not valid with --matches-file; use recorded outcomes")
        opponents = [row["opponent_rating"] for row in rows]
        wins = sum(row["won"] for row in rows)
    else:
        opponents, wins = a.opponents, a.wins
        if wins is None:
            raise ValueError("--wins is required with --opponents")
    if a.command == "performance-rating":
        result = performance_rating(opponents, wins, a.confidence, a.reference_ttr)
    elif a.command == "performance-history":
        result = performance_history(rows, a.window, a.stride, a.confidence,
                                     a.player, a.reference_ttr)
    else:
        baseline = a.player
        if rows and "player_rating" in rows[0]:
            if baseline is not None:
                raise ValueError("Use either per-match player_rating or fixed --player, not both")
            baseline = [row["player_rating"] for row in rows]
        if baseline is None:
            raise ValueError("Performance analysis requires --player or per-match player_rating")
        reference = a.reference_ttr if a.reference_ttr is not None else a.player
        result = performance_analysis(opponents, wins, baseline, a.confidence, reference)
    return {**result, "rating_kind": a.rating_kind,
            "scope": "caller-supplied rated singles; no network requests"}


def dispatch(a, c):
    cmd = a.command
    if cmd == "performance-report":
        return render_report(json.loads(read_text(a.comparison_file)))
    if cmd == "assemble-report":
        return assemble_report(read_text(a.tables_file), read_text(a.interpretation_file))
    if cmd.startswith("performance-"):
        return _performance_command(a)
    if cmd == "player-analysis":
        if a.matches_file.suffix.lower() == ".csv":
            rows, league = read_context_csv(read_match_csv, a.matches_file)
        else:
            rows, league = read_matches(a.matches_file), None
        reference, reference_date = a.reference_ttr, a.reference_date
        record = {}
        if a.ratings_file is not None:
            if a.player_id is None or a.reference_date is not None:
                raise ValueError("--ratings-file requires --player-id and supplies the reference date")
            record = read_context_csv(current_rating, a.ratings_file, a.player_id)
            reference, reference_date = record["ttr"], record["date"]
        return {**player_analysis(rows, a.player_id, reference, reference_date,
                                  a.windows, a.stride, a.k, league,
                                  player_name=record.get("player_name"), club=record.get("club")),
                "rating_kind": a.rating_kind}
    if cmd == "team-compare":
        with a.analyses_file.open("rb") as source:
            raw = source.read(8_000_001)
        if len(raw) > 8_000_000:
            raise ValueError("Team analysis input exceeds byte limit")
        return team_compare(json.loads(raw.decode("utf-8")), a.confidence, a.subset)
    if cmd == "win-probability":
        p = win_probability(a.player, a.opponent)
        return {"player": a.player, "opponent": a.opponent,
                "player_win_probability": p, "opponent_win_probability": 1-p,
                "rating_kind": a.rating_kind, "scope": "one rated singles match"}
    if cmd == "simulate-bundessystem":
        return {**simulate_bundessystem(a.home, a.away, a.n, a.seed,
                                       a.home_doubles, a.away_doubles),
                "rating_kind": a.rating_kind}
    if cmd.startswith("ttr-"):
        result = (calculate(a.player, a.opponents, a.wins, a.k) if cmd == "ttr-calculate"
                  else scenarios(a.player, a.opponents, a.k, a.target))
        return {**result, "rating_kind": a.rating_kind, "scope": "one rated event, no non-event adjustments"}
    if cmd in {"search-club", "search-player"}:
        return c.search("clubs" if cmd == "search-club" else "players", a.name, a.page)
    if cmd == "club-teams":
        return c.teams(a.club_number, a.association, a.season)
    if cmd == "group-schedule":
        return c.group_schedule(a.association, a.season, a.league, a.group_id, a.half)
    if cmd == "club-schedule":
        return c.club_schedule(a.association, a.season, a.club_number, a.club_slug)
    if cmd == "team-players":
        return c.team_players(a.team_id)
    if cmd == "team-schedule":
        return c.team_schedule(a.team_id, a.season)
    if cmd == "league-table":
        return c.table(a.association, a.group_id)
    if cmd == "match-report":
        return c.meeting(a.meeting_id)
    if cmd == "next-matches":
        season = a.season if a.team_id is not None else a.season or current_season()
        return next_matches(c, a.club_number, a.association, season, a.team, a.date,
                            team_ids=a.team_id, group_id=a.group_id, league=a.league,
                            club_slug=a.club_slug)
    if cmd == "doubles-analysis":
        return analyze_doubles(c, a.association, a.season, a.league, a.group_id,
                               a.team_id, a.half, a.last_matches,
                               meeting_ids=a.meeting_id, team_name=a.team_name)
    group = (a.association, a.season, a.league, a.group_id)
    if cmd in {"group-roster", "team-roster"}:
        roster = c.roster(*group, a.half)
        return ({**roster, "rating_kind": "qttr"} if cmd == "group-roster" else {
            "team": select_pool(roster, a.team_name), "half": a.half, "head_infos": roster["head_infos"],
            "rating_kind": "qttr"})
    if cmd in {"team-results", "team-statistics"}:
        return c.team_detail(*group, a.team_id, a.team_name, a.half,
                             "spielplan" if cmd == "team-results" else "spielerbilanzen")
    if cmd == "team-analysis":
        return {**analyze_team(c, *group, a.team_id, a.team_name, a.half, a.last_matches, a.squad_size),
                "rating_kind": "qttr"}
    raise ValueError("Unknown command")


def main(argv=None):
    args = parser().parse_args(argv)
    client = MyTTClient()
    try:
        result = dispatch(args, client)
        if isinstance(result, str):
            encoded = result.rstrip("\n")
        else:
            payload = {"command": args.command, "data": result, "sources": client.sources,
                       "request_count": client.requests}
            encoded = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)
        if args.output:
            args.output.write_text(encoded + "\n", encoding="utf-8")
            print(json.dumps({"output": str(args.output), "request_count": client.requests}))
        else:
            if len(encoded.encode("utf-8")) > 60_000:
                raise ValueError("Result too large for stdout; use --output /output/result.json")
            print(encoded)
        return 0
    except (APIError, ValueError, OSError, KeyError, TypeError, csv.Error) as exc:
        payload = {"error": str(exc), "request_count": client.requests}
        if isinstance(exc, ContextInputError):
            payload["recovery"] = resource_recovery("references/context-contract.md")
        elif isinstance(exc, ValueError) and client.requests == 0:
            # Expected offline argument validation (including combinations).
            # Do not suggest usage retries for network or response-schema failures.
            payload["recovery"] = resource_recovery()
        print(json.dumps(payload, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
