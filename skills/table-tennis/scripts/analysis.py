"""Bounded deterministic summaries; no claims about actual future availability."""
from collections import Counter
from datetime import datetime, date
from zoneinfo import ZoneInfo
from mytt_client import APIError, MissingMeeting, rows


def local_date(value):
    if not isinstance(value, str):
        raise APIError("Missing meeting date")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise APIError("Meeting date has no timezone")
    return dt.astimezone(ZoneInfo("Europe/Berlin")).date()


def team_by_name(teams, name):
    matches = [t for t in teams if str(t.get("team_name", "")).casefold() == name.casefold()]
    if len(matches) != 1:
        raise APIError("Team name must identify exactly one team in the selected season")
    return matches[0]


def next_matches(client, profile, season, day=None, team_name=None, today=None, all_teams=False):
    teams = client.teams(profile["club_number"], profile["association"], season)
    if all_teams and team_name:
        raise ValueError("Select either a specific team or all configured teams")
    names = (profile.get("teams") or [profile["default_team"]]) if all_teams else [
        team_name or profile["default_team"]]
    if not isinstance(names, list) or not 1 <= len(names) <= 8 or not all(
        isinstance(n, str) and n for n in names
    ):
        raise ValueError("Profile teams must list 1..8 exact team names")
    selected = [team_by_name(teams, name) for name in dict.fromkeys(names)]
    today = today or datetime.now(ZoneInfo("Europe/Berlin")).date()
    target = date.fromisoformat(day) if day else None
    result = []
    for team in selected:
        for meeting in client.team_schedule(team["team_id"], season):
            if target is None and (meeting.get("state") in {"completed", "cancelled", "canceled"}
                                   or meeting.get("is_completed") is True):
                continue
            d = local_date(meeting.get("date"))
            if (target is not None and d == target) or (target is None and d >= today):
                result.append({"own_team": team, "meeting": meeting, "local_date": d.isoformat()})
    result.sort(key=lambda r: (r["local_date"], r["meeting"]["date"]))
    # Return all matches on the earliest day when looking across teams.
    return result if target or not result else [r for r in result if r["local_date"] == result[0]["local_date"]]


def select_pool(roster, team_name=None, player_ids=None):
    pools = roster["teams"]
    if team_name:
        exact = [p for p in pools if str(p.get("team_name", "")).casefold() == team_name.casefold()]
        if len(exact) == 1:
            return exact[0]
    if player_ids:
        ids = set(player_ids)
        matches = [p for p in pools if ids & {str(x.get("player_id")) for x in rows(p, "teampool")}]
        if len(matches) == 1:
            return matches[0]
    raise APIError("Cannot identify unique team pool; inspect group roster and exact team name")


def summarize(pool, balances, reports, team_id, team_name, requested, squad_size):
    players = {}
    for p in rows(pool, "teampool"):
        pid = p.get("player_id")
        if pid is None:
            continue
        players[str(pid)] = {"player_id": str(pid), "first_name": p.get("player_firstname"),
                            "last_name": p.get("player_lastname"), "qttr": p.get("player_qttr"),
                            "rank": p.get("player_rank"), "team_number": p.get("team_number"),
                            "status": p.get("player_status"), "registered": True}
    season_counts = {}
    for b in balances:
        if b.get("player_id") is None:
            continue
        pid = str(b["player_id"])
        season_counts[pid] = b.get("meetings_count")
        players.setdefault(pid, {"player_id": pid, "first_name": b.get("player_firstname"),
                                 "last_name": b.get("player_lastname"), "qttr": None, "registered": False})
    counts = Counter()
    usable = 0
    for report in reports:
        if report.get("is_completed") is not True:
            continue
        names = [str(report.get("team_home", "")), str(report.get("team_guest", ""))]
        ids = [str(report.get("team_home_id", "")), str(report.get("team_guest_id", ""))]
        matches = [i for i in range(2) if ids[i] == str(team_id)] or [
            i for i in range(2) if names[i].casefold() == team_name.casefold()]
        if len(matches) != 1:
            continue
        seen = set()
        for match in report.get("match") or []:
            if not isinstance(match, dict):
                continue
            for key in (("mm_player11", "mm_player12") if matches[0] == 0 else ("mm_player21", "mm_player22")):
                p = match.get(key)
                if isinstance(p, dict) and p.get("person_id"):
                    pid = str(p["person_id"])
                    seen.add(pid)
                    players.setdefault(pid, {"player_id": pid, "first_name": p.get("firstname"),
                                             "last_name": p.get("lastname"), "qttr": None, "registered": False})
        if seen:
            counts.update(seen)
            usable += 1
    for pid, p in players.items():
        p.update(recent_appearances=counts[pid] if usable else None,
                 season_appearances=season_counts.get(pid))
    def number(x, default=0):
        try:
            return int(x)
        except (ValueError, TypeError):
            return default
    def order(p):
        return (-number(p["recent_appearances"]), -number(p["season_appearances"]),
                not p["registered"], number(p.get("rank"), 9999), p["player_id"])
    candidates = sorted(players.values(), key=order)
    predicted = candidates[:squad_size]
    ratings = [p["qttr"] for p in predicted if type(p["qttr"]) is int and p["qttr"] > 0]
    return {"registered_team": pool.get("team_name"), "reports_requested": requested,
            "usable_reports": usable, "candidates": candidates, "likely_players": predicted,
            "squad_size_assumed": squad_size, "qttr_known": len(ratings),
            "average_qttr": sum(ratings)/len(ratings) if len(ratings)==squad_size else None,
            "method": "recent observed appearances, then season appearances, then registration order",
            "warnings": ["Heuristic only; not a confirmed lineup or eligibility check.",
                         "Missing Q-TTR values are not estimated; replacements may need another roster.",
                         "Incomplete reports may omit players; zero observed appearances is not proof of absence."]}


def analyze_team(client, association, season, league, group, team, name, half, limit, squad_size):
    if not 0 <= limit <= 5 or squad_size not in {2, 3, 4, 6}:
        raise ValueError("Use 0..5 historical reports and squad size 2, 3, 4 or 6")
    roster = client.roster(association, season, league, group, half)
    ids = [str(p.get("internal_id")) for p in client.team_players(team) if p.get("internal_id")]
    pool = select_pool(roster, name, ids)
    balance_data = client.team_detail(association, season, league, group, team, name, half, "spielerbilanzen")
    schedule = client.team_detail(association, season, league, group, team, name, half, "spielplan")
    today = datetime.now(ZoneInfo("Europe/Berlin")).date()
    played = [m for m in schedule["schedule"] if m.get("meeting_id") and m.get("date")
              and local_date(m["date"]) <= today and m.get("matches_won") not in (None, "", "-")
              and m.get("matches_lost") not in (None, "", "-")]
    played.sort(key=lambda m: m["date"], reverse=True)
    selected = list(dict.fromkeys(str(m["meeting_id"]) for m in played))[:limit]
    reports = []
    missing = []
    for mid in selected:
        try:
            reports.append(client.meeting(mid))
        except MissingMeeting:
            missing.append(mid)
    summary = summarize(pool, balance_data["player_balances"], reports, team,
                        pool.get("team_name") or name, len(selected), squad_size)
    if missing:
        summary["warnings"].append("Some historical meetings have no available report.")
    return {**summary, "half": half, "head_infos": roster.get("head_infos"),
            "meeting_ids": selected, "missing_report_ids": missing}
