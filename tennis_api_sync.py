"""Free RapidAPI tennis odds ingestion with a conservative daily request cap."""
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path

import httpx

from event_identity import canonical_event_id
from sports_market_store import connect, record_event, record_market_quote

PROVIDER = "tennis_api_rapidapi"
BOOKMAKER = "marathonbet"
PINNACLE_BOOKMAKER = "pinnacle"
BASE_URL = "https://tennis-api-atp-wta-itf.p.rapidapi.com/tennis/v2/upcoming/matches"
RAPIDAPI_HOST = "tennis-api-atp-wta-itf.p.rapidapi.com"
MAX_DAILY_REQUESTS = 48  # Free tier is 50/day; reserve two calls for recovery/manual checks.
MAX_QUOTE_AGE_MINUTES = 15


def _time(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _matches(payload):
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        return []
    rows = payload.get("matches")
    if isinstance(rows, list):
        return rows
    result = payload.get("result")
    if isinstance(result, list):
        return result
    if isinstance(result, dict) and isinstance(result.get("matches"), list):
        return result["matches"]
    return []


def _competition(match):
    tournament = match.get("tournament") or {}
    name = str(tournament.get("name") or "")
    rank = tournament.get("rankId")
    match_type = str(match.get("type") or "").strip().lower()
    label = name.casefold()
    if rank == 4 or any(term in label for term in (
        "grand slam", "australian open", "roland garros", "french open",
        "wimbledon", "us open",
    )):
        return "grand_slams"
    if match_type == "wta":
        return "wta_tour"
    if match_type == "atp":
        return "atp_tour"
    return None


def normalize_snapshot(payload, *, now=None, max_quote_age_minutes=MAX_QUOTE_AGE_MINUTES):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(timezone.utc)
    events, quotes = [], []
    stats = {
        "invalid_matches": 0,
        "missing_marathonbet_odds": 0,
        "missing_pinnacle_odds": 0,
        "invalid_pinnacle_mapping": 0,
        "stale_odds": 0,
        "unmapped_competition": 0,
    }
    max_age_seconds = int(max_quote_age_minutes) * 60

    for match in _matches(payload):
        if not isinstance(match, dict):
            stats["invalid_matches"] += 1
            continue
        player1 = match.get("player1") or {}
        player2 = match.get("player2") or {}
        player1_name = str(player1.get("name") or "").strip()
        player2_name = str(player2.get("name") or "").strip()
        kickoff = _time(match.get("date") or match.get("startTime"))
        if not player1_name or not player2_name or kickoff is None or kickoff <= now:
            stats["invalid_matches"] += 1
            continue

        competition_id = _competition(match)
        if not competition_id:
            stats["unmapped_competition"] += 1
            continue

        tournament = match.get("tournament") or {}
        pre_match = match.get("preMatchOdds") or {}
        as_of = _time(pre_match.get("asOf"))
        event_id = canonical_event_id(
            "tennis", competition_id, player1_name, player2_name, kickoff.isoformat(),
        )
        events.append({
            "event_id": event_id,
            "competition_id": competition_id,
            "sport": "tennis",
            "start_time": kickoff.isoformat(),
            "participant_a": player1_name,
            "participant_b": player2_name,
            "status": "scheduled",
            "provider": PROVIDER,
            "source_observed_at": as_of.isoformat() if as_of else now.isoformat(),
            "provider_tournament_name": str(tournament.get("name") or ""),
            "provider_category_name": str(match.get("type") or ""),
        })

        if as_of is None or as_of > now or (now - as_of).total_seconds() > max_age_seconds:
            stats["stale_odds"] += 1
            continue

        # The schedule's player1/player2 prices are Marathonbet.
        if (
            str(player1.get("oddBookmaker") or "").strip().casefold() == BOOKMAKER
            and str(player2.get("oddBookmaker") or "").strip().casefold() == BOOKMAKER
        ):
            try:
                odd1 = float(player1.get("odd"))
                odd2 = float(player2.get("odd"))
            except (TypeError, ValueError):
                stats["missing_marathonbet_odds"] += 1
            else:
                if math.isfinite(odd1) and math.isfinite(odd2) and odd1 > 1 and odd2 > 1:
                    for selection, price in ((player1_name, odd1), (player2_name, odd2)):
                        quotes.append({
                            "event_id": event_id,
                            "competition_id": competition_id,
                            "sport": "tennis",
                            "market": "match_winner",
                            "selection": selection,
                            "odds": price,
                            "provider": PROVIDER,
                            "bookmaker": BOOKMAKER,
                            "point": None,
                            "captured_at": as_of.isoformat(),
                        })
                else:
                    stats["missing_marathonbet_odds"] += 1
        else:
            stats["missing_marathonbet_odds"] += 1

        # The API's odds object is Pinnacle. Map k1/k2 through id1_o/id2_o;
        # the API warns that this order can differ from player1/player2.
        pinnacle = match.get("odds") or {}
        if (
            not isinstance(pinnacle, dict)
            or str(pinnacle.get("bookmaker") or "").strip().casefold() != PINNACLE_BOOKMAKER
        ):
            stats["missing_pinnacle_odds"] += 1
            continue
        try:
            k1 = float(pinnacle.get("k1"))
            k2 = float(pinnacle.get("k2"))
        except (TypeError, ValueError):
            stats["missing_pinnacle_odds"] += 1
            continue
        id1 = str(pinnacle.get("id1_o") or "")
        id2 = str(pinnacle.get("id2_o") or "")
        player1_id = str(player1.get("id") or "")
        player2_id = str(player2.get("id") or "")
        if not player1_id or not player2_id or {id1, id2} != {player1_id, player2_id}:
            stats["invalid_pinnacle_mapping"] += 1
            continue
        if not math.isfinite(k1) or not math.isfinite(k2) or k1 <= 1 or k2 <= 1:
            stats["missing_pinnacle_odds"] += 1
            continue
        if id1 == player1_id:
            pinnacle_prices = ((player1_name, k1), (player2_name, k2))
        else:
            pinnacle_prices = ((player1_name, k2), (player2_name, k1))
        for selection, price in pinnacle_prices:
            quotes.append({
                "event_id": event_id,
                "competition_id": competition_id,
                "sport": "tennis",
                "market": "match_winner",
                "selection": selection,
                "odds": price,
                "provider": PROVIDER,
                "bookmaker": PINNACLE_BOOKMAKER,
                "point": None,
                "captured_at": as_of.isoformat(),
            })

    return {"events": events, "quotes": quotes, "stats": stats}


def _read_usage(path, today):
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError, TypeError):
        data = {}
    if data.get("date_utc") != today:
        data = {"date_utc": today, "requests": 0}
    try:
        data["requests"] = max(0, int(data.get("requests", 0)))
    except (TypeError, ValueError):
        data["requests"] = 0
    return data


def _write_usage(path, usage):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(usage, sort_keys=True))


def sync(*, connection=None, api_key=None, now=None, client=None, usage_path=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(timezone.utc)
    api_key = (api_key or os.getenv("TENNIS_API_RAPIDAPI_KEY", "")).strip()
    usage_path = usage_path or os.getenv("TENNIS_API_USAGE_FILE", "tennis_api_usage.json")
    today = now.date().isoformat()

    report = {
        "provider": PROVIDER,
        "status": "not_configured",
        "requests_made": 0,
        "requests_remaining": MAX_DAILY_REQUESTS,
        "events_received": 0,
        "events_inserted": 0,
        "quotes_received": 0,
        "quotes_inserted": 0,
        "booking_code_attempts": 0,
        "credits_consumed": 0,
    }
    if not api_key:
        report["message"] = "Set TENNIS_API_RAPIDAPI_KEY to enable the free tennis odds source."
        return report

    usage = _read_usage(usage_path, today)
    if usage["requests"] >= MAX_DAILY_REQUESTS:
        report.update({
            "status": "quota_budget_reached",
            "requests_remaining": 0,
            "daily_request_limit": MAX_DAILY_REQUESTS,
        })
        return report

    # Count the request before sending it, so provider errors cannot bypass the cap.
    usage["requests"] += 1
    _write_usage(usage_path, usage)
    report["requests_made"] = 1
    report["requests_remaining"] = max(0, MAX_DAILY_REQUESTS - usage["requests"])
    report["daily_request_limit"] = MAX_DAILY_REQUESTS

    owns_client = client is None
    http = client or httpx.Client(timeout=25.0)
    try:
        response = http.get(
            BASE_URL,
            params={
                "group": "singles",
                "include": "preMatchOdds,metadata",
                "limit": "50",
                "sortBy": "startTime",
            },
            headers={
                "X-RapidAPI-Key": api_key,
                "X-RapidAPI-Host": RAPIDAPI_HOST,
            },
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        report.update({
            "status": "provider_error",
            "error": type(exc).__name__,
        })
        return report
    finally:
        if owns_client:
            http.close()

    normalized = normalize_snapshot(payload, now=now)
    db = connection or connect()
    owns_connection = connection is None
    try:
        event_rows = [record_event(db, row, commit=False) for row in normalized["events"]]
        quote_rows = [record_market_quote(db, row, commit=False) for row in normalized["quotes"]]
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        if owns_connection:
            db.close()

    report.update({
        "status": (
            "ingested" if normalized["quotes"] else
            "no_fresh_quotes" if normalized["events"] else
            "no_events"
        ),
        "events_received": len(normalized["events"]),
        "events_inserted": sum(int(row.get("inserted", 0)) for row in event_rows),
        "quotes_received": len(normalized["quotes"]),
        "quotes_inserted": sum(int(row.get("inserted", 0)) for row in quote_rows),
        "quotes_by_bookmaker": {
            bookmaker: sum(1 for quote in normalized["quotes"] if quote["bookmaker"] == bookmaker)
            for bookmaker in (BOOKMAKER, PINNACLE_BOOKMAKER)
        },
        "skipped": normalized["stats"],
        "max_quote_age_minutes": MAX_QUOTE_AGE_MINUTES,
        "requests_remaining": max(0, MAX_DAILY_REQUESTS - usage["requests"]),
    })
    return report


def main():
    report = sync()
    report_path = os.getenv("TENNIS_API_REPORT_FILE", "tennis_api_report.json")
    Path(report_path).write_text(json.dumps(report, indent=2, sort_keys=True))
    print(json.dumps(report, sort_keys=True))
    if report.get("status") == "provider_error":
        raise SystemExit("Tennis API refresh failed; inspect the sanitized report.")


if __name__ == "__main__":
    main()
