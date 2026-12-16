"""Opt-in MoviOdds (bet365) all-sports board ingestion.

One Free-plan /odds?sport=all request is normalized for basketball, tennis,
ice hockey and football. Unknown leagues and unsupported markets are ignored.
"""
from collections import Counter
from datetime import datetime, timezone
import json
import os

import httpx

from sports_data_contracts import validate_event_payload, validate_market_quote
from sport_market_registry import get_competition
from event_identity import canonical_event_id, _team_key
from sports_market_store import connect, record_event, record_market_quote

BASE_URL = "https://moviodds.com"
PROVIDER_ID = "moviodds"
DEFAULT_COMPETITION_MAPPINGS = {
    "NBA": "nba", "Euroleague": "euroleague", "NCAAB": "ncaa_mens", "WNCAAB": "ncaa_womens",
    "NHL": "nhl", "KHL": "khl", "AHL": "ahl", "SHL": "shl", "Liiga": "liiga",
    "ATP": "atp_tour", "ATP Tour": "atp_tour", "WTA": "wta_tour", "WTA Tour": "wta_tour",
    "ATP Challenger Tour": "atp_tour", "WTA 125": "wta_tour",
    "Premier League": "eng_premier_league", "England Premier League": "eng_premier_league",
    "Bundesliga": "ger_bundesliga", "Germany Bundesliga": "ger_bundesliga",
    "Ligue 1": "fra_ligue_1", "France Ligue 1": "fra_ligue_1",
    "La Liga": "esp_la_liga", "Spain La Liga": "esp_la_liga",
    "Serie A": "ita_serie_a", "Italy Serie A": "ita_serie_a",
    "UEFA Champions League": "uefa_champions_league",
    "UEFA Europa League": "uefa_europa_league",
    "Major League Soccer": "usa_mls", "MLS": "usa_mls", "J1 League": "jpn_j1",
    "Liga MX": "mex_liga_mx", "Copa del Rey": "esp_copa_del_rey",
    "Championship": "eng_championship", "Eredivisie": "ned_eredivisie",
    "Primeira Liga": "por_primeira_liga", "Scottish Premiership": "sco_premiership",
    "Argentine Primera Division": "arg_primera", "Saudi Pro League": "sau_pro_league",
    "Super Lig": "tur_super_lig",
    "Germany Bundesliga I": "ger_bundesliga",
    "England Championship": "eng_championship",
    "Copa Espana": "esp_copa_del_rey",
    "Japan J1 League": "jpn_j1",
    "Mexico Liga MX": "mex_liga_mx",
    "USA Major League Soccer": "usa_mls",
    "Argentina Primera Division": "arg_primera",
    "Saudi Arabia Pro League": "sau_pro_league",
    "Turkey Super Lig": "tur_super_lig",
    "Netherlands Eredivisie": "ned_eredivisie",
    "Portugal Primeira Liga": "por_primeira_liga",
    "Scotland Premiership": "sco_premiership",
}
SPORT_MAP = {
    "basketball": "basketball",
    "tennis": "tennis",
    "ice_hockey": "ice_hockey",
    "soccer": "football",
}
MARKET_MAP = {
    "game": "side",
    "game: to win": "side",
    "to win": "side",
    "to win match": "side",
    "match winner": "side",
    "full time result": "side",
    "match odds": "side",
}


class MoviOddsError(RuntimeError):
    """Raised for authentication, transport, or malformed provider responses."""


class MoviOdds:
    def __init__(self, api_key=None, client=None, base_url=BASE_URL):
        self.api_key = api_key or os.getenv("MOVIODDS_API_KEY")
        if not self.api_key:
            raise MoviOddsError("MOVIODDS_API_KEY is not configured")
        self.client = client
        self.base_url = base_url.rstrip("/")

    def fetch_board(self, sport="all"):
        params = {"sport": sport}
        headers = {"X-API-Key": self.api_key, "Accept-Encoding": "gzip"}
        try:
            response = (
                httpx.get(f"{self.base_url}/odds", params=params, headers=headers, timeout=90.0)
                if self.client is None else
                self.client.get(f"{self.base_url}/odds", params=params, headers=headers, timeout=90.0)
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            suffix = f" (HTTP {status})" if status else ""
            raise MoviOddsError(f"MoviOdds board request failed{suffix}") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("matches"), list):
            raise MoviOddsError("MoviOdds returned a malformed odds board")
        if payload.get("warming") is True:
            raise MoviOddsError("MoviOdds board is warming; retry after its cache loads")
        return payload


def _aware(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _selection(raw, match, sport):
    value = str(raw.get("side") or raw.get("label") or "").strip()
    home = str(match.get("home") or "").strip()
    away = str(match.get("away") or "").strip()
    if sport != "football":
        # MoviOdds uses short team labels (e.g. "Bos Celtics", "Phi Flyers")
        # while other feeds store canonical full names. Resolve known aliases
        # to the exact event participant so the same bookmaker joins correctly.
        key = _team_key(value)
        if key == _team_key(home):
            return home
        if key == _team_key(away):
            return away
        return value
    key = value.casefold()
    if key in {"1", "home", "home team"} or key == home.casefold():
        return "home"
    if key in {"x", "draw", "tie"}:
        return "draw"
    if key in {"2", "away", "away team"} or key == away.casefold():
        return "away"
    return ""


def _market_quote(match, raw, competition_id, sport, server_time, event_id):
    group_name = str(raw.get("group_name") or "").strip().casefold()
    mapped = MARKET_MAP.get(group_name)
    if not mapped or raw.get("suspended") is True:
        return None
    kind = mapped
    market = {
        "football": "1x2",
        "tennis": "match_winner",
        "basketball": "moneyline",
        "ice_hockey": "moneyline",
    }.get(sport)
    if not market:
        return None
    group_id = str(raw.get("group_id") or "")
    group_status = match.get("group_status") or {}
    status = group_status.get(group_id) if isinstance(group_status, dict) else None
    if not isinstance(status, dict) or status.get("stale") is True:
        return None
    captured = _aware(status.get("polled_at"))
    server = _aware(server_time)
    if captured is None or server is None or (server - captured).total_seconds() < -60:
        return None
    if (server - captured).total_seconds() > 15 * 60:
        return None
    try:
        odds = float(raw.get("odds_dec"))
    except (TypeError, ValueError):
        return None
    if kind != "side":
        return None
    line_name = str(raw.get("line") or "").strip().casefold()
    allowed = ("to win", "full time result", "match winner", "match odds", "1x2")
    if line_name and not any(token in line_name for token in allowed):
        return None
    selection = _selection(raw, match, sport)
    if not selection:
        return None
    quote = {
        "event_id": event_id,
        "competition_id": competition_id,
        "sport": sport,
        "market": market,
        "selection": selection,
        "odds": odds,
        "provider": PROVIDER_ID,
        "bookmaker": "bet365",
        "point": None,
        "captured_at": captured.isoformat(),
    }
    try:
        return validate_market_quote(quote)
    except (TypeError, ValueError):
        return None


def normalize_board(payload, competition_mappings):
    """Normalize explicitly mapped leagues from the all-sports board."""
    if not isinstance(competition_mappings, dict) or not competition_mappings:
        raise ValueError("explicit MoviOdds league-to-competition mappings are required")
    server_time = payload.get("server_time")
    server = _aware(server_time)
    if server is None:
        raise MoviOddsError("MoviOdds response is missing a valid server_time")
    events, quotes = [], []
    ignored_leagues = set()
    event_counts, quote_counts = Counter(), Counter()
    for match in payload["matches"]:
        if not isinstance(match, dict):
            continue
        raw_sport = str(match.get("sport") or "").strip().lower()
        sport = SPORT_MAP.get(raw_sport)
        if not sport:
            continue
        league = str(match.get("league") or "").strip()
        competition_id = competition_mappings.get(league)
        if not competition_id and sport == "tennis":
            league_key = league.casefold()
            if league_key.startswith("challenger "):
                competition_id = "atp_tour"
            elif league_key.startswith("wta 125"):
                competition_id = "wta_tour"
        competition = get_competition(competition_id) if competition_id else None
        if not competition or competition.get("sport") != sport:
            ignored_leagues.add(league or "(missing)")
            continue
        observed = _aware(match.get("polled_at"))
        kickoff = _aware(match.get("kickoff_utc"))
        provider_event_id = str(match.get("id") or "").strip()
        home, away = str(match.get("home") or "").strip(), str(match.get("away") or "").strip()
        if not provider_event_id or not home or not away or kickoff is None:
            continue
        if observed is None or (server - observed).total_seconds() > 15 * 60:
            continue
        event_id = canonical_event_id(sport, competition_id, home, away, kickoff.isoformat())
        event = validate_event_payload({
            "event_id": event_id,
            "competition_id": competition_id,
            "sport": sport,
            "start_time": kickoff.isoformat(),
            "home_or_player_a": home,
            "away_or_player_b": away,
            "status": "live" if match.get("in_play") is True else "scheduled",
            "provider": PROVIDER_ID,
            "source_observed_at": observed.isoformat(),
            "provider_tournament_name": league,
        })
        events.append(event)
        event_counts[sport] += 1
        raw_quotes = match.get("quotes")
        if not isinstance(raw_quotes, list):
            continue
        for raw in raw_quotes:
            if not isinstance(raw, dict):
                continue
            quote = _market_quote(match, raw, competition_id, sport, server_time, event_id)
            if quote:
                quotes.append(quote)
                quote_counts[sport] += 1
    return {
        "provider": PROVIDER_ID,
        "bookmaker": "bet365",
        "fetched_at": server.isoformat(),
        "events": events,
        "quotes": quotes,
        "sport_counts": {
            sport: {"events": event_counts[sport], "quotes": quote_counts[sport]}
            for sport in sorted(set(event_counts) | set(quote_counts))
        },
        "ignored_leagues": sorted(ignored_leagues)[:100],
        "ignored_league_count": len(ignored_leagues),
    }


def sync_board(adapter, connection, competition_mappings):
    payload = adapter.fetch_board("all")
    snapshot = normalize_board(payload, competition_mappings)
    try:
        event_results = [record_event(connection, item, commit=False) for item in snapshot["events"]]
        quote_results = [record_market_quote(connection, item, commit=False) for item in snapshot["quotes"]]
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return {
        "provider": PROVIDER_ID,
        "bookmaker": "bet365",
        "status": "completed",
        "events_received": len(snapshot["events"]),
        "events_inserted": sum(row["inserted"] for row in event_results),
        "quotes_received": len(snapshot["quotes"]),
        "quotes_inserted": sum(row["inserted"] for row in quote_results),
        "sport_counts": snapshot["sport_counts"],
        "ignored_leagues": snapshot["ignored_leagues"],
        "ignored_league_count": snapshot["ignored_league_count"],
        "message": "bet365 source quotes only; bookmaker booking-code matching remains a separate verification step.",
    }


def main():
    mappings = dict(DEFAULT_COMPETITION_MAPPINGS)
    raw = os.getenv("MOVIODDS_COMPETITION_MAPPINGS")
    if raw:
        mappings.update(json.loads(raw))
    adapter = MoviOdds()
    connection = connect()
    try:
        report = sync_board(adapter, connection, mappings)
    finally:
        connection.close()
    with open("moviodds_sync.json", "w", encoding="utf-8") as output:
        json.dump(report, output, indent=2, sort_keys=True)
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
