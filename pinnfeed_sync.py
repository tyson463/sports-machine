"""PinnFeed REST ingestion for the configured basketball + ice-hockey Free plan."""
from datetime import datetime, timezone
import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from oddspapi_sync import map_competition
from sports_market_store import connect, record_event, record_market_quote
from event_identity import canonical_event_id

BASE_URL = "https://pinnfeed.io/v1"
PROVIDER = "pinnfeed"


def _time(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _competition(event):
    provider_sport = str(event.get("sport") or "").lower()
    sport = {
        "soccer": "football",
        "hockey": "ice_hockey",
    }.get(provider_sport, provider_sport)
    league = event.get("league") or {}
    name, group = str(league.get("name") or ""), str(league.get("group") or "")
    if sport == "football":
        return "football", map_competition("football", name, group)
    if sport in {"basketball", "ice_hockey"}:
        return sport, map_competition(sport, name, group)
    if sport == "tennis":
        label = (name + " " + group).casefold()
        if any(x in label for x in ("grand slam", "australian open", "french open", "roland garros", "wimbledon", "us open")):
            return "tennis", "grand_slams"
        if "wta 125" in label:
            return "tennis", "wta_tour"
        if "challenger" in label:
            return "tennis", "atp_tour"
        if "wta" in label or "women" in label:
            return "tennis", "wta_tour"
        if "atp" in label or "men" in label:
            return "tennis", "atp_tour"
    return None, None


def normalize_snapshot(payload, *, now=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(timezone.utc)
    as_of = _time(payload.get("asOf"))
    if as_of is None:
        raise ValueError("PinnFeed response is missing a valid asOf timestamp")
    events, quotes = [], []
    stats = {"unmapped_competition": 0, "unsupported_market": 0, "invalid_market": 0}
    for event in payload.get("events", []):
        if not isinstance(event, dict) or event.get("live") is True:
            continue
        start = _time(event.get("startTime"))
        if event.get("id") is None or not event.get("home") or not event.get("away") or start is None or start <= now:
            continue
        sport, competition_id = _competition(event)
        if not competition_id:
            stats["unmapped_competition"] += 1
            continue
        event_id = canonical_event_id(sport, competition_id, str(event["home"]), str(event["away"]), start.isoformat())
        league = event.get("league") or {}
        events.append({
            "event_id": event_id, "competition_id": competition_id, "sport": sport,
            "start_time": start.isoformat(), "participant_a": str(event["home"]),
            "participant_b": str(event["away"]), "status": "scheduled",
            "provider": PROVIDER, "source_observed_at": as_of.isoformat(),
            "provider_tournament_name": str(league.get("name") or ""),
            "provider_category_name": str(league.get("group") or ""),
        })
        for market in event.get("markets", []):
            if not isinstance(market, dict) or market.get("main") is not True or market.get("live") is True:
                continue
            cutoff, updated = _time(market.get("cutoffAt")), _time(market.get("updatedAt"))
            if cutoff is None or cutoff <= now or updated is None or updated > as_of:
                stats["invalid_market"] += 1
                continue
            kind = str(market.get("type") or "").lower()
            market_map = {
                "football": {"moneyline": "1x2", "total": "totals", "spread": "asian_handicap"},
                "tennis": {"moneyline": "match_winner", "total": "total_games", "spread": "game_handicap"},
                "basketball": {"moneyline": "moneyline", "total": "game_totals", "spread": "spread"},
                "ice_hockey": {"moneyline": "moneyline", "total": "game_totals", "spread": "puck_line"},
            }
            internal_market = market_map[sport].get(kind)
            if not internal_market:
                stats["unsupported_market"] += 1
                continue
            try:
                line = float(market["line"]) if market.get("line") is not None else None
            except (TypeError, ValueError):
                line = None
            for outcome in market.get("outcomes", []):
                name = str(outcome.get("name") or "").lower()
                selection = (
                    str(event["home"]) if name == "home" else
                    str(event["away"]) if name == "away" else
                    "Draw" if name == "draw" and sport == "football" else
                    "Over" if name == "over" else
                    "Under" if name == "under" else None
                )
                try:
                    odds = float(outcome.get("decimal"))
                except (TypeError, ValueError):
                    continue
                if not selection or odds <= 1:
                    continue
                point = None
                if internal_market in {"totals", "total_games", "game_totals", "asian_handicap", "game_handicap", "spread", "puck_line"}:
                    raw_point = outcome.get("points")
                    if raw_point is None:
                        raw_point = line
                        if kind == "spread" and name == "away" and raw_point is not None:
                            raw_point = -float(raw_point)
                    try:
                        point = float(raw_point) if raw_point is not None else None
                    except (TypeError, ValueError):
                        point = None
                    if point is None:
                        stats["invalid_market"] += 1
                        continue
                quotes.append({
                    "event_id": event_id, "competition_id": competition_id, "sport": sport,
                    "market": internal_market, "selection": selection, "odds": odds,
                    "provider": PROVIDER, "bookmaker": "pinnacle", "point": point,
                    # PinnFeed Free is a delayed snapshot: the quote was observed
                    # at this snapshot time even when its price last changed earlier.
                    "captured_at": as_of.isoformat(),
                })
    return {"events": events, "quotes": quotes, "as_of": as_of.isoformat(), "stats": stats}


def ingest_payload(connection, payload, *, now=None):
    normalized = normalize_snapshot(payload, now=now)
    try:
        event_rows = [record_event(connection, row, commit=False) for row in normalized["events"]]
        quote_rows = [record_market_quote(connection, row, commit=False) for row in normalized["quotes"]]
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return {
        "provider": PROVIDER, "status": "ingested",
        "events_received": len(payload.get("events", [])),
        "events_inserted": sum(x["inserted"] for x in event_rows),
        "quotes_normalized": len(normalized["quotes"]),
        "quotes_inserted": sum(x["inserted"] for x in quote_rows),
        "as_of": normalized["as_of"], "skipped": normalized["stats"],
    }


def sync(*, connection=None, api_key=None, now=None):
    api_key = (api_key or os.getenv("PINNFEED_KEY", "")).strip()
    if not api_key:
        return {"provider": PROVIDER, "status": "not_configured", "requests_made": 0}
    owns_connection = connection is None
    connection = connection or connect()
    requests_made = 0
    try:
        # Free PinnFeed permits two selected sports in the account dashboard.
        # Football/tennis already have broader coverage; reserve these slots for
        # basketball and hockey (PinnFeed's REST slug for ice hockey).
        sports_request = Request(f"{BASE_URL}/sports", headers={"Accept": "application/json", "x-api-key": api_key})
        try:
            with urlopen(sports_request, timeout=15) as response:
                sports_payload = json.loads(response.read().decode("utf-8"))
            requests_made += 1
        except HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")[:250]
            raise RuntimeError(f"PinnFeed sports preflight HTTP {error.code}: {detail}") from None
        except (URLError, TimeoutError, json.JSONDecodeError) as error:
            raise RuntimeError(f"PinnFeed sports preflight failed: {type(error).__name__}") from None
        sports = sports_payload.get("sports") if isinstance(sports_payload, dict) else None
        if not isinstance(sports, list):
            raise RuntimeError("PinnFeed sports preflight returned no sports list")
        sports_in_plan = sorted({
            str(item.get("slug") or "").lower()
            for item in sports
            if isinstance(item, dict) and item.get("inPlan") is True
        })
        required_sports = {"basketball", "hockey"}
        if not required_sports.issubset(set(sports_in_plan)):
            return {
                "provider": PROVIDER,
                "status": "target_sports_not_in_plan",
                "required_sports": sorted(required_sports),
                "sports_in_plan": sports_in_plan,
                "requests_made": requests_made,
                "events_inserted": 0,
                "quotes_inserted": 0,
            }

        params = urlencode({"sport": "basketball,hockey", "market": "moneyline,spread,total", "main": "true", "live": "false", "limit": 500})
        request = Request(f"{BASE_URL}/odds?{params}", headers={"Accept": "application/json", "x-api-key": api_key})
        try:
            with urlopen(request, timeout=20) as response:
                payload = json.loads(response.read().decode("utf-8"))
                delay = response.headers.get("X-Data-Delay-Seconds")
            requests_made += 1
        except HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")[:250]
            raise RuntimeError(f"PinnFeed HTTP {error.code}: {detail}") from None
        except (URLError, TimeoutError, json.JSONDecodeError) as error:
            raise RuntimeError(f"PinnFeed request failed: {type(error).__name__}") from None
        data_delay_seconds = int(delay) if delay and delay.isdigit() else None
        # Never ingest PinnFeed's paid real-time response in this zero-cost
        # pipeline. The documented Free REST plan is explicitly delayed 30s.
        if data_delay_seconds != 30:
            return {
                "provider": PROVIDER,
                "status": "free_plan_delay_not_confirmed",
                "data_delay_seconds": data_delay_seconds,
                "sports_in_plan": sports_in_plan,
                "requests_made": requests_made,
                "events_inserted": 0,
                "quotes_inserted": 0,
            }
        report = ingest_payload(connection, payload, now=now)
        report["data_delay_seconds"] = data_delay_seconds
        report["sports_in_plan"] = sports_in_plan
        report["requests_made"] = requests_made
        report["status"] = "ingested" if report["quotes_inserted"] else "no_eligible_quotes"
        return report
    except Exception as error:
        return {"provider": PROVIDER, "status": "provider_error", "error": str(error)[:400], "requests_made": requests_made, "quotes_inserted": 0}
    finally:
        if owns_connection:
            connection.close()


if __name__ == "__main__":
    result = sync()
    with open(os.getenv("PINNFEED_SYNC_REPORT", "pinnfeed_sync.json"), "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2, sort_keys=True)
    print(json.dumps({k: v for k, v in result.items() if k != "error"}, sort_keys=True))
