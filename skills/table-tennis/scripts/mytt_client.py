"""Small anonymous, read-only client for the documented myTT JSON routes."""
from datetime import datetime, timezone
import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler

BASE = "https://www.mytischtennis.de"
MAX_BYTES = 2_000_000


class APIError(RuntimeError):
    pass


class ScheduleSchemaError(APIError):
    """The schedule loader returned an unsupported data shape."""


class MissingMeeting(APIError):
    """Meeting data is absent, rather than a rate limit or access failure."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def segment(value):
    value = str(value)
    if not value or value in {".", ".."} or len(value) > 160 or any(ord(c) < 32 for c in value) or "/" in value or "\\" in value:
        raise ValueError("Invalid path segment")
    return quote(value, safe="")


def identifier(value):
    value = str(value)
    if not re.fullmatch(r"[0-9]{1,20}", value):
        raise ValueError("Expected numeric ID")
    return value


def season_code(value):
    if not re.fullmatch(r"\d{2}--\d{2}", value) or (int(value[:2])+1)%100 != int(value[-2:]):
        raise ValueError("Expected consecutive season, e.g. 26--27")
    return value


def rows(data, key=None):
    value = data.get(key) if key and isinstance(data, dict) else data if key is None else None
    if not isinstance(value, list) or not all(isinstance(x, dict) for x in value):
        raise APIError("Unexpected response schema: " + str(key or "list"))
    return value


def schedule_rows(data, *keys):
    """Normalize documented flat and date-grouped schedule payloads.

    Reject unknown envelopes rather than reporting them as empty schedules.
    """
    from datetime import date

    def is_date(key):
        try:
            return isinstance(key, str) and date.fromisoformat(key).isoformat() == key
        except ValueError:
            return False

    def flatten(value):
        if isinstance(value, dict) and all(is_date(k) for k in value) and value:
            value = [value]
        if not isinstance(value, list):
            raise ScheduleSchemaError("Unexpected schedule collection")
        result = []
        for item in value:
            if not isinstance(item, dict):
                raise ScheduleSchemaError("Unexpected schedule row")
            if "date" in item:
                if not isinstance(item["date"], str):
                    raise ScheduleSchemaError("Invalid meeting date")
                result.append(item)
            elif item and all(is_date(k) for k in item):
                for batch in item.values():
                    if not isinstance(batch, list) or not all(
                        isinstance(row, dict) and isinstance(row.get("date"), str) for row in batch
                    ):
                        raise ScheduleSchemaError("Unexpected date-grouped schedule")
                    result.extend(batch)
            else:
                raise ScheduleSchemaError("Unexpected schedule row")
        return result

    if not isinstance(data, dict):
        raise ScheduleSchemaError("Missing schedule data object")
    for key in keys:
        if key in data:
            value = data[key]
            if isinstance(value, dict) and "meetings" in value:
                value = value["meetings"]
            return flatten(value)
    raise ScheduleSchemaError("Unexpected schedule schema; expected " + " or ".join(keys))


def meeting_team_ids(meeting):
    """Return explicit home/away IDs, or fail on an incomplete detailed row."""
    try:
        home = identifier(meeting["team_home_id"])
        away = identifier(meeting["team_away_id"])
    except (KeyError, ValueError, TypeError) as exc:
        raise ScheduleSchemaError("Detailed schedule lacks explicit home/away team IDs") from exc
    if home == away:
        raise ScheduleSchemaError("Identical home and away team IDs")
    return home, away


class MyTTClient:
    def __init__(self, budget=20, timeout=8, opener=None):
        if not 1 <= budget <= 20:
            raise ValueError("Request budget must be 1..20")
        self.budget = budget
        self.timeout = timeout
        self.opener = opener or build_opener(ProxyHandler({}), NoRedirect())
        self.cache = {}
        self.sources = []
        self.requests = 0

    def _request(self, path, params=None, form=None):
        url = BASE + path + ("?" + urlencode(params) if params else "")
        body = urlencode(form).encode() if form is not None else None
        key = (url, body)
        if key in self.cache:
            return self.cache[key]
        if self.requests >= self.budget:
            raise APIError("Request budget exhausted; no automatic continuation")
        self.requests += 1
        headers = {"Accept": "application/json", "User-Agent": "cli-agent-table-tennis/0.1"}
        if body is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        request = Request(url, data=body, headers=headers)
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                raw = response.read(MAX_BYTES + 1)
        except HTTPError as exc:
            if exc.code == 404 and path.startswith("/api/meeting/"):
                raise MissingMeeting("Meeting data not found") from exc
            if exc.code == 429:
                raise APIError("myTT rate limit reached; stop requests and respect Retry-After") from exc
            raise APIError(f"myTT HTTP {exc.code}; no retry or redirect") from exc
        except (URLError, OSError, TimeoutError) as exc:
            raise APIError("myTT connection failed") from exc
        if len(raw) > MAX_BYTES:
            raise APIError("Response exceeds size limit")
        try:
            result = json.loads(raw)
        except (ValueError, UnicodeError) as exc:
            raise APIError("Expected JSON response") from exc
        if not isinstance(result, dict):
            raise APIError("Expected JSON object")
        if result.get("error"):
            raise APIError("myTT returned an application error")
        self.sources.append({"url": url, "retrieved_at": datetime.now(timezone.utc).isoformat(),
                             "method": "POST" if body is not None else "GET",
                             **({"query": form["query"]} if form is not None else {})})
        self.cache[key] = result
        return result

    def search(self, kind, query, page=1):
        if kind not in {"clubs", "players"} or not 3 <= len(query.strip()) <= 100 or not 1 <= page <= 10:
            raise ValueError("Invalid search (3..100 characters, page 1..10)")
        result = self._request("/api/search/" + kind, form={"query": query.strip(), "page": page, "pagesize": 20})
        fields = ("clubname", "clubnr", "organization_short", "external_id") if kind == "clubs" else (
            "firstname", "lastname", "internal_id", "person_id", "club_name", "licence_club")
        return {"results": [{k: row.get(k) for k in fields} for row in rows(result, "results")],
                "page": result.get("page"), "pages_count": result.get("pages_count"), "total_count": result.get("total_count")}

    def teams(self, club, association, season):
        result = self._request("/api/ttr/teams", {"clubNumber": identifier(club), "organization": segment(association)})
        season = season_code(season).replace("--", "/")
        return [r for r in rows(result, "data") if r.get("season") == season]

    def team_players(self, team):
        return rows(self._request("/api/ttr/team/players", {"teamId": identifier(team)}), "data")

    def team_schedule(self, team, season):
        return rows(self._request("/api/ttr/team/schedule", {"teamId": identifier(team), "season": season_code(season)}), "data")

    def _group(self, association, season, league, group, suffix, route):
        path = f"/click-tt/{segment(association)}/{season_code(season)}/ligen/{segment(league)}/gruppe/{identifier(group)}/{suffix}"
        return self._request(path, {"_data": "routes/click-tt+/$association+/$season+/$type+/" + route}).get("data")

    def roster(self, association, season, league, group, half):
        if half not in {"vr", "rr"}:
            raise ValueError("Roster requires vr or rr")
        data = self._group(association, season, league, group, "mannschaftsmeldungen/" + half,
                           "$groupname.gruppe.$urlid+/mannschaftsmeldungen.$filter")
        return {"teams": rows(data, "teampools"), "head_infos": data.get("head_infos"), "half": half}

    def group_schedule(self, association, season, league, group, half="gesamt"):
        if half not in {"gesamt", "vr", "rr"}:
            raise ValueError("Invalid schedule half")
        data = self._group(association, season, league, group, "spielplan/" + half,
                           "$groupname.gruppe.$urlid+/spielplan.$filter")
        meetings = schedule_rows(data, "meetings")
        # A group schedule must provide unambiguous team identities for filtering.
        for meeting in meetings:
            meeting_team_ids(meeting)
        return {"head_infos": data.get("head_infos"), "schedule": meetings}

    def team_detail(self, association, season, league, group, team, name, half, kind):
        if half not in {"gesamt", "vr", "rr"} or kind not in {"spielplan", "spielerbilanzen"}:
            raise ValueError("Invalid team detail")
        team = identifier(team)
        if kind == "spielplan":
            # Use the documented group schedule, then filter by exact team ID.
            # Unlike the team-specific frontend route this needs no team-name slug.
            schedule = self.group_schedule(association, season, league, group, half)
            return {**schedule, "schedule": [m for m in schedule["schedule"]
                                             if team in meeting_team_ids(m)]}
        data = self._group(association, season, league, group,
                           f"mannschaft/{team}/{segment(name)}/{kind}/{half}",
                           "($groupname).gruppe.$urlid_.mannschaft.$teamid.$teamname+/" + kind + ".$filter")
        return {"head_infos": data.get("head_infos") if isinstance(data, dict) else None,
                "player_balances": rows(data, "player_balances")}

    def table(self, association, group):
        return rows(self._request(f"/api/league-table/{segment(association)}/{identifier(group)}"), "data")

    def meeting(self, meeting):
        result = self._request(f"/api/meeting/{identifier(meeting)}/live").get("data")
        if result is None:
            raise MissingMeeting("Missing meeting data")
        if not isinstance(result, dict):
            raise APIError("Unexpected meeting data schema")
        return result

    def club_schedule(self, association, season, club, slug="x"):
        path = f"/click-tt/{segment(association)}/{season_code(season)}/verein/{identifier(club)}/{segment(slug)}/spielplan"
        result = self._request(path, {"_data": "routes/click-tt+/$association+/$season+/verein.$clubid.$clubname+/spielplan"}).get("data")
        meetings = schedule_rows(result, "meetings", "schedule")
        for meeting in meetings:
            meeting_team_ids(meeting)
        return meetings
