"""Bounded deterministic summaries; no claims about actual future availability."""
from collections import Counter
from datetime import datetime, date
from zoneinfo import ZoneInfo
from mytt_client import APIError, MissingMeeting, identifier, meeting_team_ids, rows, season_code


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


def next_matches(client, club_number, association, season, team_names=None, day=None, today=None,
                 *, team_ids=None, group_id=None, league=None, club_slug=None):
    """Use known IDs, optionally selecting a detailed group or club schedule."""
    if (team_names is None) == (team_ids is None):
        raise ValueError("Provide either exact team names or team IDs, not both")
    today = today or datetime.now(ZoneInfo("Europe/Berlin")).date()
    target = date.fromisoformat(day) if day is not None else None
    if day is not None and day != target.isoformat():
        raise ValueError("Expected date YYYY-MM-DD")
    if team_ids is not None:
        if not isinstance(season, str):
            raise ValueError("Explicit season is required with team IDs")
        season_code(season)
        if group_id is not None:
            if association is None or club_number is not None or club_slug is not None:
                raise ValueError("Group schedule requires association and group ID, not club arguments")
            identifier(group_id)
        elif club_number is not None:
            if association is None or league is not None:
                raise ValueError("Club schedule requires association and club number, not league")
            identifier(club_number)
        elif association is not None or league is not None or club_slug is not None:
            raise ValueError("Detailed schedule requires group ID or club number")
        if not isinstance(team_ids, (list, tuple)) or not 1 <= len(team_ids) <= 8:
            raise ValueError("Provide 1..8 verified team IDs")
        ids = [identifier(t) for t in team_ids]
        selected = [{"team_id": t, "season": season.replace("--", "/")}
                    for t in dict.fromkeys(ids)]
    else:
        if group_id is not None or league is not None or club_slug is not None:
            raise ValueError("Detailed schedules require explicit team IDs")
        if not isinstance(team_names, (list, tuple)) or not 1 <= len(team_names) <= 8 or not all(
            isinstance(n, str) and n.strip() for n in team_names
        ):
            raise ValueError("Provide 1..8 exact team names")
        if club_number is None or association is None:
            raise ValueError("Exact team names require club number and association")
        season_code(season)
        teams = client.teams(club_number, association, season)
        selected = [team_by_name(teams, name) for name in dict.fromkeys(team_names)]
    detailed = None
    if group_id is not None:
        detailed = client.group_schedule(association, season, league or "x", group_id)["schedule"]
    elif team_ids is not None and club_number is not None:
        detailed = client.club_schedule(association, season, club_number, club_slug or "x")
    result = []
    for team in selected:
        own_id = identifier(team["team_id"])
        meetings = (client.team_schedule(own_id, season) if detailed is None else
                    [m for m in detailed if own_id in meeting_team_ids(m)])
        for meeting in meetings:
            if target is None and (meeting.get("state") in {"done", "completed", "cancelled", "canceled"}
                                   or meeting.get("is_completed") is True
                                   or meeting.get("is_meeting_complete") is True):
                continue
            d = local_date(meeting.get("date"))
            if (target is not None and d == target) or (target is None and d >= today):
                entry = {"own_team": team, "meeting": meeting, "local_date": d.isoformat()}
                if detailed is not None:
                    home, away = meeting_team_ids(meeting)
                    is_home = own_id == home
                    entry.update(is_home=is_home, opponent_team_id=away if is_home else home,
                                 opponent_team_name=meeting.get("team_away" if is_home else "team_home"),
                                 meeting_id=meeting.get("meeting_id"), location=meeting.get("location"))
                else:
                    entry["is_home"] = None
                result.append(entry)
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
