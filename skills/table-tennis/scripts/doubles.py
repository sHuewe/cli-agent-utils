"""Descriptive doubles history from bounded, completed team match reports."""
from datetime import datetime
from zoneinfo import ZoneInfo
from collections import Counter

from analysis import local_date
from mytt_client import APIError, MissingMeeting, identifier, meeting_team_ids

MAX_MEETINGS = 19  # One schedule request plus at most 19 reports.


def _player(value):
    if not isinstance(value, dict):
        return None
    pid = value.get("person_id")
    if not isinstance(pid, str) or not pid.strip() or len(pid) > 80:
        return None
    if not all(c.isascii() and (c.isalnum() or c in "-_") for c in pid):
        return None
    return {"player_id": pid, "first_name": value.get("firstname"),
            "last_name": value.get("lastname")}


def _pair(game, side):
    keys = ("mm_player11", "mm_player12") if side == 0 else ("mm_player21", "mm_player22")
    players = [_player(game.get(k)) for k in keys]
    if any(p is None for p in players) or players[0]["player_id"] == players[1]["player_id"]:
        return None
    return sorted(players, key=lambda p: p["player_id"])


def _sets(value):
    if type(value) is int and 0 <= value <= 4:
        return value
    if isinstance(value, str) and value in {"0", "1", "2", "3", "4"}:
        return int(value)
    return None


def _side(report, team, team_name, fixture=None):
    """Use explicit report IDs or trusted schedule side; exact names as fallback."""
    home = report.get("team_home_id")
    away = report.get("team_guest_id", report.get("team_away_id"))
    side = None
    if home is not None and away is not None:
        ids = (str(home), str(away))
        if ids.count(team) != 1:
            return None
        side = ids.index(team)
    if fixture is not None:
        ids = meeting_team_ids(fixture)
        if ids.count(team) != 1:
            return None
        scheduled_side = ids.index(team)
        if side is not None and side != scheduled_side:
            return None
        # Reject a conflicting explicit ID even when only one is present.
        if any(v is not None and str(v) != ids[i] for i, v in enumerate((home, away))):
            return None
        side = scheduled_side
        for key, actual in (("team_home", report.get("team_home")),
                            ("team_away", report.get("team_guest", report.get("team_away")))):
            expected = fixture.get(key)
            if isinstance(actual, str) and isinstance(expected, str) and actual.casefold() != expected.casefold():
                return None
    if side is None and team_name:
        names = (report.get("team_home"), report.get("team_guest", report.get("team_away")))
        matches = [i for i, name in enumerate(names)
                   if isinstance(name, str) and name.casefold() == team_name.casefold()]
        if len(matches) == 1:
            candidate = matches[0]
            ids = (home, away)
            if (ids[candidate] is None or str(ids[candidate]) == team) and str(ids[1-candidate]) != team:
                side = candidate
    return side


def summarize_doubles(reports, team_id, team_name=None):
    """Aggregate only observed, completed doubles with both pairs and valid scores.

    reports contains (meeting ID, report, optional verified schedule row).
    Pair ordering is irrelevant; neither singles nor hypothetical combinations count.
    """
    team_id = identifier(team_id)
    pairs = {}
    excluded = Counter()
    usable = []
    skipped_reports = []
    seen_meetings = set()
    for mid, report, fixture in reports:
        if mid in seen_meetings:
            continue
        seen_meetings.add(mid)
        if not isinstance(report, dict) or report.get("is_completed") is not True:
            skipped_reports.append({"meeting_id": mid, "reason": "not_completed"})
            continue
        side = _side(report, team_id, team_name, fixture)
        games = report.get("match")
        if side is None or not isinstance(games, list):
            skipped_reports.append({"meeting_id": mid, "reason": "unverified_team_or_missing_matches"})
            continue
        if any(report.get(k) is True for k in ("is_walkover", "walkover", "is_letter_na", "is_letter_w", "is_letter_w2")):
            skipped_reports.append({"meeting_id": mid, "reason": "walkover"})
            continue
        if fixture is not None and any(fixture.get(k) is True for k in
                                      ("is_letter_na", "is_letter_w", "is_letter_w2")):
            skipped_reports.append({"meeting_id": mid, "reason": "walkover"})
            continue
        day = fixture.get("date") if fixture is not None else report.get("scheduled")
        if isinstance(day, str):
            try:
                day = local_date(day).isoformat()
            except (ValueError, APIError):
                day = None
        else:
            day = None
        counted = 0
        for game in games:
            if not isinstance(game, dict):
                excluded["invalid_row"] += 1
                continue
            if game.get("game_type") != "double":
                # Some reports omit the type; do not silently count ambiguous rows.
                if game.get("game_type") != "single":
                    excluded["unknown_game_type"] += 1
                continue
            if any(game.get(k) is True for k in ("is_walkover", "walkover", "is_forfeit", "forfeit", "is_not_played")):
                excluded["walkover"] += 1
                continue
            own, opponent = _pair(game, side), _pair(game, 1-side)
            if own is None or opponent is None or set(p["player_id"] for p in own) & set(p["player_id"] for p in opponent):
                excluded["missing_or_conflicting_player_ids"] += 1
                continue
            home, guest = _sets(game.get("sets_home")), _sets(game.get("sets_guest"))
            if home is None or guest is None or max(home, guest) not in (3, 4) or min(home, guest) >= max(home, guest):
                excluded["incomplete_or_invalid_score"] += 1
                continue
            # 4:3 (best of seven) and 3:2 (best of five) are valid.
            own_sets, opponent_sets = (home, guest) if side == 0 else (guest, home)
            key = tuple(p["player_id"] for p in own)
            entry = pairs.setdefault(key, {"players": own, "played": 0, "wins": 0, "losses": 0,
                                            "sets_won": 0, "sets_lost": 0, "matches": []})
            won = own_sets > opponent_sets
            entry["played"] += 1
            entry["wins"] += int(won)
            entry["losses"] += int(not won)
            entry["sets_won"] += own_sets
            entry["sets_lost"] += opponent_sets
            entry["matches"].append({"meeting_id": mid, "date": day, "is_home": side == 0,
                                     "match_name": game.get("match_name"), "opponents": opponent,
                                     "sets_won": own_sets, "sets_lost": opponent_sets, "won": won})
            counted += 1
        if counted:
            usable.append(mid)
        else:
            skipped_reports.append({"meeting_id": mid, "reason": "no_countable_doubles"})
    result = list(pairs.values())
    for entry in result:
        entry["win_rate"] = entry["wins"] / entry["played"]
        # Chronological history, independent of input report order.
        entry["matches"].sort(key=lambda m: (m["date"] or "", m["meeting_id"], m["match_name"] or ""))
    result.sort(key=lambda p: (-p["played"], -p["wins"], tuple(x["player_id"] for x in p["players"])))
    return {"team_id": team_id, "usable_reports": len(usable), "usable_meeting_ids": usable,
            "skipped_reports": skipped_reports, "excluded_games": dict(excluded),
            "doubles_played": sum(p["played"] for p in result), "pairs": result,
            "warnings": ["Descriptive sample, not a forecast or opponent-strength-adjusted rating.",
                         "Only observed pairs in the selected reports; no hypothetical combinations.",
                         "Explicit walkovers and invalid/incomplete scores are excluded; unflagged walkovers cannot always be identified."]}


def analyze_doubles(client, association, season, league, group, team, half="gesamt",
                    limit=10, *, today=None, meeting_ids=None, team_name=None):
    team = identifier(team)
    today = today or datetime.now(ZoneInfo("Europe/Berlin")).date()
    if type(limit) is not int or not 1 <= limit <= MAX_MEETINGS:
        raise ValueError("Use 1..19 historical meetings")
    if meeting_ids is not None:
        if not 1 <= len(meeting_ids) <= MAX_MEETINGS:
            raise ValueError("Use 1..19 verified meeting IDs")
        if any(v is not None for v in (association, season, league, group)):
            raise ValueError("Use either meeting IDs or group schedule parameters")
        selected = [(mid, None) for mid in dict.fromkeys(identifier(m) for m in meeting_ids)]
    else:
        if any(v is None for v in (association, season, group)):
            raise ValueError("Group schedule mode requires association, season and group ID")
        schedule = client.group_schedule(association, season, league or "x", group, half)["schedule"]
        # Scheduled 0:0 rows are not played matches.
        eligible = [m for m in schedule if team in meeting_team_ids(m) and m.get("meeting_id")
                    and m.get("date") and local_date(m["date"]) <= today
                    and m.get("state") not in {"scheduled", "cancelled", "canceled"}
                    and (m.get("state") in {"done", "completed"}
                         or m.get("is_meeting_complete") is True
                         or m.get("is_completed") is True)]
        eligible.sort(key=lambda m: datetime.fromisoformat(m["date"].replace("Z", "+00:00")), reverse=True)
        unique = {}
        for meeting in eligible:
            unique.setdefault(identifier(meeting["meeting_id"]), meeting)
        selected = list(unique.items())[:limit]
    reports, missing = [], []
    for mid, fixture in selected:
        try:
            reports.append((mid, client.meeting(mid), fixture))
        except MissingMeeting:
            missing.append(mid)
    return {**summarize_doubles(reports, team, team_name),
            "half": half if meeting_ids is None else None,
            "reports_requested": len(selected), "meeting_ids": [mid for mid, _ in selected],
            "missing_report_ids": missing,
            "scope": "selected completed team meetings only"}
