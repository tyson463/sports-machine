"""Opt-in MoviOdds (bet365) board ingestion.

Only explicitly mapped leagues and conservative market mappings are persisted.
The provider is recorded as MoviOdds and bookmaker as bet365; these prices are
never represented as FanSport/SportyBet quotes.
"""
from datetime import datetime, timezone
import json
import os

import httpx

from sports_data_contracts import validate_event_payload, validate_market_quote
from sports_market_store import connect, record_event, record_market_quote

BASE_URL = "https://moviodds.com"
PROVIDER_ID = "moviodds"
# Conservative, documented market names only. Unknown names are ignored.
MARKET_MAP = {
    "game: to win": ("moneyline", "label"),
    "game winner": ("moneyline", "label"),
    "to win match": ("match_winner", "label"),
    "game: total": ("game_totals", "total"),
    "game total": ("game_totals", "total"),
    "game totals": ("game_totals", "total"),
    "total points": ("game_totals", "total"),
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

    def fetch_board(self, sport="basketball"):
        params = {"sport": sport}
        headers = {"X-API-Key": self.api_key, "Accept-Encoding": "gzip"}
        try:
            response = (
                httpx.get(f"{self.base_url}/odds", params=params, headers=headers, timeout=45.0)
                if self.client is None else
                self.client.get(f"{self.base_url}/odds", params=params, headers=headers, timeout=45.0)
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


def _market_quote(match, raw, competition_id, sport, server_time):
    group_name = str(raw.get("group_name") or "").strip().casefold()
    mapped = MARKET_MAP.get(group_name)
    if not mapped or raw.get("suspended") is True:
        return None
    market, kind = mapped
    group_id = str(raw.get("group_id") or "")
    group_status = match.get("group_status") or {}
    status = group_status.get(group_id) if isinstance(group_status, dict) else None
    if not isinstance(status, dict) or status.get("stale") is True:
        return None
    captured = _aware(status.get("polled_at"))
    server = _aware(server_time)
    if captured is None or server is None or (server - captured).total_seconds() < -60:
        return None
    # The core platform's quote freshness gate remains authoritative (15 min).
    if (server - captured).total_seconds() > 15 * 60:
        return None
    try:
        odds = float(raw.get("odds_dec"))
    except (TypeError, ValueError):
        return None
    if kind == "label":
        selection = str(raw.get("label") or "").strip()
        point = None
    else:
        selection = str(raw.get("side") or "").strip().casefold()
        line = raw.get("line")
        try:
            point = float(line)
        except (TypeError, ValueError):
            return None
        if selection not in {"over", "under"}:
            return None
    if not selection:
        return None
    quote = {
        "event_id": str(match.get("id") or ""),
        "competition_id": competition_id,
        "sport": sport,
        "market": market,
        "selection": selection,
        "odds": odds,
        "provider": PROVIDER_ID,
        "bookmaker": "bet365",
        "point": point,
        "captured_at": captured.isoformat(),
    }
    try:
        return validate_market_quote(quote)
    except (TypeError, ValueError):
        return None


def normalize_board(payload, competition_mappings):
    """Normalize only explicit exact league-name -> registered competition mappings."""
    if not isinstance(competition_mappings, dict) or not competition_mappings:
        raise ValueError("explicit MoviOdds league-to-competition mappings are required")
    server_time = payload.get("server_time")
    server = _aware(server_time)
    if server is None:
        raise MoviOddsError("MoviOdds response is missing a valid server_time")
    events, quotes = [], []
    ignored_leagues = set()
    for match in payload["matches"]:
        if not isinstance(match, dict):
            continue
        sport = str(match.get("sport") or "basketball").strip().lower()
        if sport != "basketball":
            continue
        league = str(match.get("league") or "").strip()
        competition_id = competition_mappings.get(league)
        if not competition_id:
            ignored_leagues.add(league or "(missing)")
            continue
        observed = _aware(match.get("polled_at"))
        kickoff = _aware(match.get("kickoff_utc"))
        event_id = str(match.get("id") or "").strip()
        home, away = str(match.get("home") or "").strip(), str(match.get("away") or "").strip()
        if not event_id or not home or not away or kickoff is None:
            continue
        if observed is None or (server - observed).total_seconds() > 15 * 60:
            continue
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
        raw_quotes = match.get("quotes")
        if not isinstance(raw_quotes, list):
            continue
        for raw in raw_quotes:
            if not isinstance(raw, dict):
                continue
            quote = _market_quote(match, raw, competition_id, sport, server_time)
            if quote:
                quotes.append(quote)
    return {
        "provider": PROVIDER_ID,
        "bookmaker": "bet365",
        "fetched_at": server.isoformat(),
        "events": events,
        "quotes": quotes,
        "ignored_leagues": sorted(ignored_leagues),
    }


def sync_board(adapter, connection, competition_mappings):
    payload = adapter.fetch_board("basketball")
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
        "ignored_leagues": snapshot["ignored_leagues"],
        "message": "bet365 source quotes only; bookmaker booking-code matching remains a separate verification step.",
    }


def main():
    raw = os.getenv("MOVIODDS_COMPETITION_MAPPINGS", '{"NBA":"nba"}')
    mappings = json.loads(raw)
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
