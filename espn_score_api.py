"""Unauthenticated ESPN scoreboard fallback for final match scores.

ESPN's public scoreboard endpoints are undocumented and may change. This
adapter normalizes only completed events with both team scores present; it
never infers a final result from an in-progress or incomplete event.
"""
from datetime import datetime, timedelta, timezone

import httpx


BASE_URL = "https://site.api.espn.com/apis/site/v2/sports"

# Keys are The Odds API sport keys already used by the settlement mappings.
ESPN_LEAGUES = {
    "soccer_uefa_europa_league": [("soccer", "uefa.europa")],
    "soccer_uefa_champs_league": [("soccer", "uefa.champions")],
    "soccer_epl": [("soccer", "eng.1")],
    "soccer_efl_champ": [("soccer", "eng.2")],
    "soccer_spain_la_liga": [("soccer", "esp.1")],
    "soccer_italy_serie_a": [("soccer", "ita.1")],
    "soccer_germany_bundesliga": [("soccer", "ger.1")],
    "soccer_france_ligue_one": [("soccer", "fra.1")],
    "soccer_netherlands_eredivisie": [("soccer", "ned.1")],
    "soccer_portugal_primeira_liga": [("soccer", "por.1")],
    "soccer_spl": [("soccer", "sco.1")],
    "soccer_argentina_primera_division": [("soccer", "arg.1")],
    "soccer_usa_mls": [("soccer", "usa.1")],
    "soccer_japan_j_league": [("soccer", "jpn.1")],
    "soccer_saudi_arabia_pro_league": [("soccer", "ksa.1")],
    "soccer_turkey_super_league": [("soccer", "tur.1")],
    "icehockey_nhl": [("hockey", "nhl")],
    "baseball_mlb": [("baseball", "mlb")],
    "basketball_nba": [("basketball", "nba")],
    "basketball_wnba": [("basketball", "wnba")],
    "basketball_euroleague": [("basketball", "euroleague"), ("basketball", "euro-league")],
    "basketball_ncaab": [("basketball", "mens-college-basketball")],
    "basketball_wncaab": [("basketball", "womens-college-basketball")],
    "americanfootball_nfl": [("football", "nfl")],
}


class ESPNScoreFeedError(RuntimeError):
    """Raised when ESPN cannot provide a usable scoreboard response."""


def _scoreboard_events(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("events"), list):
        raise ESPNScoreFeedError("ESPN returned an unexpected scoreboard payload.")
    normalized = []
    for event in payload["events"]:
        if not isinstance(event, dict):
            continue
        competitions = event.get("competitions")
        if not isinstance(competitions, list) or not competitions:
            continue
        competitors = competitions[0].get("competitors")
        if not isinstance(competitors, list):
            continue
        teams = {}
        for competitor in competitors:
            if not isinstance(competitor, dict):
                continue
            side = competitor.get("homeAway")
            team = competitor.get("team") or {}
            name = team.get("displayName") or team.get("name") or team.get("shortDisplayName")
            score = competitor.get("score")
            if side in {"home", "away"} and name:
                teams[side] = (str(name), score)
        if set(teams) != {"home", "away"}:
            continue
        status_type = ((event.get("status") or {}).get("type") or {})
        completed = status_type.get("completed") is True or status_type.get("state") == "post"
        scores = []
        for side in ("home", "away"):
            name, raw_score = teams[side]
            try:
                value = int(str(raw_score))
            except (TypeError, ValueError):
                scores = []
                break
            if value < 0:
                scores = []
                break
            scores.append({"name": name, "score": value})
        normalized.append({
            "id": str(event.get("id") or ""),
            "home_team": teams["home"][0],
            "away_team": teams["away"][0],
            "commence_time": event.get("date"),
            "completed": completed and len(scores) == 2,
            "status_detail": str(status_type.get("detail") or status_type.get("shortDetail") or ""),
            "scores": scores,
            "_score_provider": "espn",
        })
    return normalized


def fetch_espn_scores(*, sport_key, days_from=3, now=None, client=None):
    """Fetch daily scoreboards from ESPN and normalize them for slip settlement."""
    candidates = ESPN_LEAGUES.get(str(sport_key).strip())
    if not candidates:
        raise ESPNScoreFeedError(f"No ESPN scoreboard mapping for {sport_key!r}.")
    if isinstance(days_from, bool) or not isinstance(days_from, int) or not 1 <= days_from <= 7:
        raise ValueError("days_from must be an integer between 1 and 7")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(timezone.utc)
    dates = [(now.date() - timedelta(days=offset)).strftime("%Y%m%d")
             for offset in range(days_from, -1, -1)]

    last_error = None
    empty_result = None
    for sport, league in candidates:
        events = []
        try:
            for date in dates:
                url = f"{BASE_URL}/{sport}/{league}/scoreboard"
                if client is None:
                    response = httpx.get(url, params={"dates": date, "limit": 500}, timeout=20.0)
                else:
                    response = client.get(url, params={"dates": date, "limit": 500}, timeout=20.0)
                response.raise_for_status()
                events.extend(_scoreboard_events(response.json()))
            result = {
                "provider": "espn",
                "score_provider": "espn",
                "sport_key": sport_key,
                "source_url": f"{BASE_URL}/{sport}/{league}/scoreboard",
                "fetched_at": now.isoformat(),
                "events": events,
                "event_count": len(events),
                "completed_count": sum(1 for event in events if event["completed"]),
                "requests_remaining": None,
            }
            if result["completed_count"]:
                return result
            empty_result = result
        except (httpx.HTTPError, ValueError, ESPNScoreFeedError) as error:
            last_error = error
            continue
    if empty_result is not None:
        return empty_result
    raise ESPNScoreFeedError(str(last_error or "ESPN scoreboard request failed."))
