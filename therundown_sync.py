"""Quota-bounded TheRundown v2 odds ingestion.

One sport snapshot per run. Uses the free-plan main moneyline market and
three free affiliates only. Every quote must carry its source updated_at;
missing timestamps are rejected rather than relabelled as fresh.
"""
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path

import httpx

from sports_data_contracts import validate_event_payload, validate_market_quote
from sports_market_store import connect, record_event, record_market_quote


PROVIDER = "therundown"
BASE_URL = "https://therundown.io/api/v2"
AFFILIATES = {
    "3": "Pinnacle",
    "19": "DraftKings",
    "22": "BetMGM",
    "23": "FanDuel",
}

# Only competitions already present in sport_market_registry are enabled.
# IDs are from TheRundown's public /api/v2/sports catalogue.
SPORT_ROTATION = (
    (2, "american_football", "nfl", "NFL"),
    (3, "baseball", "mlb", "Major League Baseball"),
    (4, "basketball", "nba", "NBA"),
    (5, "basketball", "ncaa_mens", "NCAA Men's Basketball"),
    (6, "ice_hockey", "nhl", "NHL"),
    (7, "mma", "mma_mixed_martial_arts", "UFC/MMA"),
    (8, "basketball", "wnba", "WNBA"),
    (10, "football", "usa_mls", "Major League Soccer"),
    (11, "football", "eng_premier_league", "Premier League"),
    (12, "football", "fra_ligue_1", "Ligue 1"),
    (13, "football", "ger_bundesliga", "Bundesliga"),
    (14, "football", "esp_la_liga", "La Liga"),
    (15, "football", "ita_serie_a", "Serie A"),
    (16, "football", "uefa_champions_league", "UEFA Champions League"),
    (19, "football", "jpn_j1", "J1 League"),
    (20, "cricket", "cricket_ipl", "Indian Premier League"),
    (21, "cricket", "cricket_international_t20", "International T20"),
    (33, "football", "uefa_europa_league", "UEFA Europa League"),
    (38, "tennis", "atp_tour", "ATP Tour"),
    (39, "tennis", "wta_tour", "WTA Tour"),
)

AFFILIATES_BY_SPORT = {
    4: "3,19,23",  # NBA availability confirmed by the read-only account probe.
}

WINNER_MARKET = {
    "football": "1x2",
    "basketball": "moneyline",
    "tennis": "match_winner",
    "baseball": "moneyline",
    "ice_hockey": "moneyline",
    "american_football": "moneyline",
    "cricket": "match_winner",
    "mma": "fight_winner",
}


def american_to_decimal(value):
    """Convert American odds to decimal odds without rounding source data."""
    number = float(value)
    if not math.isfinite(number) or number == 0:
        raise ValueError("American price must be a finite non-zero number")
    if number > 0:
        result = 1.0 + number / 100.0
    else:
        result = 1.0 + 100.0 / abs(number)
    if not math.isfinite(result) or result <= 1:
        raise ValueError("Converted decimal odds are invalid")
    return result


def _aware_time(value):
    if not value:
        return None
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _event_start(event):
    candidates = [
        event.get("event_date"),
        event.get("start_time"),
        event.get("start_at"),
    ]
    schedule = event.get("schedule")
    if isinstance(schedule, dict):
        candidates.extend([
            schedule.get("start_time"),
            schedule.get("event_date"),
            schedule.get("date"),
        ])
    for value in candidates:
        try:
            parsed = _aware_time(value)
        except (TypeError, ValueError):
            parsed = None
        if parsed is not None:
            return parsed
    return None


def _participants(event):
    teams = event.get("teams")
    if not isinstance(teams, list) or len(teams) < 2:
        return None, None
    home = next((row for row in teams if isinstance(row, dict) and row.get("is_home") is True), None)
    away = next((row for row in teams if isinstance(row, dict) and row.get("is_away") is True), None)
    if home is not None and away is not None:
        first, second = home, away
    else:
        valid = [row for row in teams if isinstance(row, dict)]
        if len(valid) < 2:
            return None, None
        first, second = valid[0], valid[1]
    a = str(first.get("name") or first.get("mascot") or "").strip()
    b = str(second.get("name") or second.get("mascot") or "").strip()
    if not a or not b or a.casefold() == b.casefold():
        return None, None
    return a, b


def _event_status(event, kickoff, now):
    score = event.get("score")
    status = str(score.get("event_status") or "").upper() if isinstance(score, dict) else ""
    if any(token in status for token in ("FINAL", "IN_PROGRESS", "HALFTIME", "POSTPONED", "CANCELLED")):
        return None
    return "scheduled" if kickoff > now else None


def normalize_snapshot(payload, *, sport_id, sport, competition_id,
                       competition_name, fetched_at, now=None):
    """Return validated event and quote rows for one mapped sport snapshot."""
    now = now or datetime.now(timezone.utc)
    events, quotes = [], []
    rejected_quotes = 0
    rows = payload.get("events", []) if isinstance(payload, dict) else []
    if not isinstance(rows, list):
        raise ValueError("TheRundown events response is malformed")

    internal_market = WINNER_MARKET[sport]
    for item in rows:
        if not isinstance(item, dict) or not item.get("event_id"):
            continue
        kickoff = _event_start(item)
        participant_a, participant_b = _participants(item)
        if kickoff is None or not participant_a or not participant_b:
            continue
        status = _event_status(item, kickoff, now)
        if status is None:
            continue
        event_id = "therundown:%s:%s" % (sport_id, str(item["event_id"]))
        try:
            normalized_event = validate_event_payload({
                "event_id": event_id,
                "competition_id": competition_id,
                "sport": sport,
                "start_time": kickoff.isoformat(),
                "participant_a": participant_a,
                "participant_b": participant_b,
                "status": status,
                "provider": PROVIDER,
                "source_observed_at": fetched_at.isoformat(),
                "provider_tournament_name": competition_name,
            })
        except (TypeError, ValueError):
            continue
        events.append(normalized_event)

        for market in item.get("markets") or []:
            if not isinstance(market, dict) or str(market.get("market_id")) != "1":
                continue
            for participant in market.get("participants") or []:
                if not isinstance(participant, dict):
                    continue
                selection = str(participant.get("name") or "").strip()
                if not selection:
                    continue
                for line in participant.get("lines") or []:
                    if not isinstance(line, dict):
                        continue
                    raw_point = line.get("value")
                    try:
                        point = float(raw_point) if raw_point not in (None, "") else None
                    except (TypeError, ValueError):
                        rejected_quotes += 1
                        continue
                    prices = line.get("prices") or {}
                    if not isinstance(prices, dict):
                        continue
                    for affiliate_id, price_row in prices.items():
                        bookmaker = AFFILIATES.get(str(affiliate_id))
                        if bookmaker is None or not isinstance(price_row, dict):
                            continue
                        if price_row.get("closed_at") or price_row.get("is_closed") is True:
                            continue
                        # The source timestamp is mandatory; never relabel an old
                        # or undated price with our fetch time.
                        captured_at = _aware_time(price_row.get("updated_at"))
                        if captured_at is None:
                            rejected_quotes += 1
                            continue
                        try:
                            decimal_odds = american_to_decimal(price_row.get("price"))
                            quote = validate_market_quote({
                                "event_id": event_id,
                                "competition_id": competition_id,
                                "sport": sport,
                                "market": internal_market,
                                "selection": selection,
                                "odds": decimal_odds,
                                "provider": PROVIDER,
                                "bookmaker": bookmaker,
                                "point": point,
                                "captured_at": captured_at.isoformat(),
                            })
                        except (TypeError, ValueError):
                            rejected_quotes += 1
                            continue
                        quotes.append(quote)
    return {
        "events": events,
        "quotes": quotes,
        "events_seen": len(rows),
        "rejected_quotes": rejected_quotes,
    }


def selected_sport(run_number=None, sport_id=None):
    if sport_id is not None:
        requested = int(sport_id)
        match = next((row for row in SPORT_ROTATION if row[0] == requested), None)
        if match is None:
            raise ValueError("Unsupported TheRundown sport id")
        return match, SPORT_ROTATION.index(match)
    try:
        number = int(run_number if run_number is not None else os.getenv("GITHUB_RUN_NUMBER", "0"))
    except (TypeError, ValueError):
        number = 0
    index = max(0, number) % len(SPORT_ROTATION)
    return SPORT_ROTATION[index], index


def sync(*, connection=None, api_key=None, now=None, run_number=None,
         sport_id=None, client=None):
    api_key = (api_key or os.getenv("THERUNDOWN_API_KEY", "")).strip()
    now = now or datetime.now(timezone.utc)
    report = {
        "provider": PROVIDER,
        "status": "not_configured" if not api_key else "started",
        "sports_considered": len(SPORT_ROTATION),
        "requests_made": 0,
        "data_points_billed": None,
        "events_seen": 0,
        "events_inserted": 0,
        "quotes_received": 0,
        "quotes_inserted": 0,
        "rejected_quotes": 0,
        "booking_code_attempts": 0,
        "credits_consumed": 0,
    }
    if not api_key:
        return report

    selected, rotation_index = selected_sport(run_number=run_number, sport_id=sport_id)
    provider_sport_id, sport, competition_id, competition_name = selected
    day = now.astimezone(timezone.utc).date().isoformat()
    params = {
        "offset": "0",
        "market_ids": os.getenv("THERUNDOWN_MARKET_IDS", "1"),
        "affiliate_ids": os.getenv("THERUNDOWN_AFFILIATE_IDS", AFFILIATES_BY_SPORT.get(provider_sport_id, "19,22,23")),
        "main_line": "true",
        "hide_closed": "true",
    }
    url = "%s/sports/%s/events/%s" % (BASE_URL, provider_sport_id, day)
    owns_client = client is None
    http = client or httpx.Client(timeout=20.0)
    db = connection or connect()
    try:
        try:
            response = http.get(url, params=params, headers={"X-TheRundown-Key": api_key})
            report["requests_made"] = 1
            report["http_status"] = response.status_code
            report["data_points_billed"] = response.headers.get("X-Datapoints")
            response.raise_for_status()
            payload = response.json()
            fetched_at = datetime.now(timezone.utc)
            normalized = normalize_snapshot(
                payload,
                sport_id=provider_sport_id,
                sport=sport,
                competition_id=competition_id,
                competition_name=competition_name,
                fetched_at=fetched_at,
                now=now,
            )
            report.update({
                "status": "ingested" if normalized["quotes"] else (
                    "no_fresh_quotes" if normalized["events"] else "no_events"
                ),
                "sport_id": provider_sport_id,
                "sport": sport,
                "competition_id": competition_id,
                "competition": competition_name,
                "rotation_index": rotation_index,
                "events_seen": normalized["events_seen"],
                "events_received": len(normalized["events"]),
                "quotes_received": len(normalized["quotes"]),
                "bookmakers_received": sorted({row.get("bookmaker") for row in normalized["quotes"] if row.get("bookmaker")}),
                "rejected_quotes": normalized["rejected_quotes"],
            })
            event_results = [
                record_event(db, row, commit=False)
                for row in normalized["events"]
            ]
            quote_results = [
                record_market_quote(db, row, commit=False)
                for row in normalized["quotes"]
            ]
            db.commit()
            report["events_inserted"] = sum(row["inserted"] for row in event_results)
            report["quotes_inserted"] = sum(row["inserted"] for row in quote_results)
        except httpx.HTTPStatusError as exc:
            report.update({
                "status": "rate_limited" if exc.response.status_code == 429 else "provider_error",
                "http_status": exc.response.status_code,
                "error": "TheRundown request returned HTTP %s" % exc.response.status_code,
            })
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            db.rollback()
            report.update({
                "status": "provider_error",
                "error": "TheRundown sync failed: %s" % type(exc).__name__,
            })
    finally:
        if owns_client:
            http.close()
        if connection is None:
            db.close()
    return report


def main():
    report = sync()
    target = os.getenv("THERUNDOWN_SYNC_REPORT", "therundown_sync.json")
    Path(target).write_text(json.dumps(report, indent=2, sort_keys=True))
    print(json.dumps(report, sort_keys=True))
    if report.get("status") == "provider_error":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
