"""Read-only Kenya bookmaker market ingestion for BetPawa + SportyBet.

The module reads public prematch catalogues only. It never logs in, places a
wager, or creates a booking code. A fixture is admitted only when both books
offer a valid full-time 1X2 market, so the downstream engine has two independent
bookmaker prices for each admitted fixture.
"""
from datetime import datetime, timezone
import json
import os
import time
from pathlib import Path

from betpawa_direct_booking import _request as betpawa_request, _search_events
from event_identity import canonical_event_id
from oddspapi_sync import map_competition
from sportybet_direct_booking import _fixtures
from sports_data_contracts import validate_event_payload, validate_market_quote


SPORTYBET_PROVIDER = "sportybet"
BETPAWA_PROVIDER = "betpawa"
SPORTYBET_BOOKMAKER = "SportyBet Kenya"
BETPAWA_BOOKMAKER = "BetPawa Kenya"
MAX_FIXTURES = 15


def _kickoff_from_sportybet(event):
    value = event.get("estimateStartTime")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        parsed = datetime.fromtimestamp(float(value) / 1000.0, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    return parsed


def _competition(tournament, event):
    sport = event.get("sport") if isinstance(event.get("sport"), dict) else {}
    category = sport.get("category") if isinstance(sport.get("category"), dict) else {}
    nested_tournament = category.get("tournament") if isinstance(category.get("tournament"), dict) else {}
    competition_name = (
        tournament.get("name") or nested_tournament.get("name")
        or event.get("competitionName") or event.get("tournamentName") or ""
    )
    category_name = (
        tournament.get("categoryName") or category.get("name")
        or event.get("categoryName") or ""
    )
    return str(competition_name), str(category_name), map_competition(
        "football", str(competition_name), str(category_name)
    )


def _sportybet_1x2(event, participant_a, participant_b):
    quotes = []
    for market in event.get("markets") or []:
        description = str(market.get("desc") or "").strip().casefold()
        market_id = str(market.get("id") or "")
        status = str(market.get("status", "0")).casefold()
        if market_id != "1" and description not in {"1x2", "match result", "full time result"}:
            continue
        if status not in {"0", "active", "open"}:
            continue
        for outcome in market.get("outcomes") or []:
            if outcome.get("isActive") is False:
                continue
            outcome_id = str(outcome.get("id") or "")
            label = str(outcome.get("desc") or "").strip().casefold()
            selection = (
                participant_a if outcome_id == "1" or label in {"home", "home win"}
                else "Draw" if outcome_id == "2" or label in {"draw", "tie"}
                else participant_b if outcome_id == "3" or label in {"away", "away win"}
                else None
            )
            try:
                odds = float(outcome.get("odds"))
            except (TypeError, ValueError):
                continue
            if selection and odds > 1:
                quotes.append({
                    "market": "1x2", "selection": selection, "odds": odds,
                    "provider": SPORTYBET_PROVIDER, "bookmaker": SPORTYBET_BOOKMAKER,
                    "point": None,
                })
    unique = {item["selection"]: item for item in quotes}
    return [unique[key] for key in (participant_a, "Draw", participant_b) if key in unique]


def _betpawa_1x2(detail, participant_a, participant_b):
    quotes = []
    for market in detail.get("markets") or []:
        market_type = market.get("marketType") or {}
        description = str(market_type.get("displayName") or "").casefold()
        if "1x2" not in description or "1up" in description or "2up" in description or "first half" in description:
            continue
        for row in market.get("row") or []:
            for price in row.get("prices") or []:
                label = str(price.get("name") or "").strip().casefold()
                selection = (
                    participant_a if label in {"1", "home", "home win"}
                    else "Draw" if label in {"x", "draw", "tie"}
                    else participant_b if label in {"2", "away", "away win"}
                    else None
                )
                try:
                    odds = float(price.get("odds"))
                except (TypeError, ValueError):
                    continue
                if selection and odds > 1:
                    quotes.append({
                        "market": "1x2", "selection": selection, "odds": odds,
                        "provider": BETPAWA_PROVIDER, "bookmaker": BETPAWA_BOOKMAKER,
                        "point": None,
                    })
    unique = {item["selection"]: item for item in quotes}
    return [unique[key] for key in (participant_a, "Draw", participant_b) if key in unique]


def build_batch(*, now=None, max_fixtures=MAX_FIXTURES, pause_seconds=0.35):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(timezone.utc)
    if not isinstance(max_fixtures, int) or isinstance(max_fixtures, bool) or max_fixtures < 1:
        raise ValueError("max_fixtures must be a positive integer")

    payload = _fixtures()
    data = payload.get("data") or {}
    tournaments = data.get("tournaments") or []
    candidates = []
    for tournament in tournaments:
        if not isinstance(tournament, dict):
            continue
        for event in tournament.get("events") or []:
            if not isinstance(event, dict):
                continue
            kickoff = _kickoff_from_sportybet(event)
            if kickoff is None or kickoff <= now or kickoff > now.replace(microsecond=0) + __import__("datetime").timedelta(hours=72):
                continue
            home = str(event.get("homeTeamName") or "").strip()
            away = str(event.get("awayTeamName") or "").strip()
            if not home or not away:
                continue
            competition_name, category_name, competition_id = _competition(tournament, event)
            if not competition_id:
                continue
            sporty_quotes = _sportybet_1x2(event, home, away)
            if len({q["selection"] for q in sporty_quotes}) != 3:
                continue
            candidates.append({
                "event": event, "tournament": tournament, "kickoff": kickoff,
                "home": home, "away": away, "competition_id": competition_id,
                "competition_name": competition_name, "category_name": category_name,
                "sporty_quotes": sporty_quotes,
            })

    candidates.sort(key=lambda item: item["kickoff"])
    events, quotes, matched, skipped = [], [], 0, []
    observed_at = now.isoformat()
    seen = set()

    for item in candidates:
        if matched >= max_fixtures:
            break
        event_id = canonical_event_id(
            "football", item["competition_id"], item["home"], item["away"],
            item["kickoff"].isoformat(),
        )
        if event_id in seen:
            continue
        seen.add(event_id)
        leg = {
            "sport": "football",
            "participant_a": item["home"],
            "participant_b": item["away"],
            "kickoff": item["kickoff"].isoformat(),
        }
        try:
            betpawa_event = _search_events(leg)
            detail = betpawa_request("GET", "v4/events/" + str(betpawa_event["id"]))
            betpawa_quotes = _betpawa_1x2(detail, item["home"], item["away"])
            if len({q["selection"] for q in betpawa_quotes}) != 3:
                skipped.append({"event": event_id, "reason": "betpawa_mainline_1x2_incomplete"})
                continue
        except Exception as error:
            skipped.append({"event": event_id, "reason": str(error)[:220]})
            time.sleep(pause_seconds)
            continue

        common = {
            "event_id": event_id,
            "competition_id": item["competition_id"],
            "sport": "football",
            "start_time": item["kickoff"].isoformat(),
            "participant_a": item["home"],
            "participant_b": item["away"],
            "status": "scheduled",
            "source_observed_at": observed_at,
        }
        events.extend([
            validate_event_payload({
                **common, "provider": SPORTYBET_PROVIDER,
                "provider_tournament_name": item["competition_name"],
                "provider_category_name": item["category_name"],
            }),
            validate_event_payload({
                **common, "provider": BETPAWA_PROVIDER,
                "provider_tournament_name": item["competition_name"],
                "provider_category_name": item["category_name"],
            }),
        ])
        for raw_quote in item["sporty_quotes"] + betpawa_quotes:
            quotes.append(validate_market_quote({
                **raw_quote,
                "event_id": event_id,
                "competition_id": item["competition_id"],
                "sport": "football",
                "captured_at": observed_at,
            }))
        matched += 1
        time.sleep(pause_seconds)

    return {
        "events": events,
        "quotes": quotes,
        "report": {
            "provider": "kenya_bookmakers",
            "status": "ready" if quotes else "no_matched_fixtures",
            "sportybet_fixtures_seen": len(candidates),
            "two_bookmaker_fixtures": matched,
            "events_prepared": len(events),
            "quotes_prepared": len(quotes),
            "skipped_count": len(skipped),
            "skipped_sample": skipped[:12],
            "observed_at": observed_at,
        },
    }


def main():
    max_fixtures = int(os.getenv("KENYA_BOOKMAKER_MAX_FIXTURES", str(MAX_FIXTURES)))
    pause_seconds = float(os.getenv("KENYA_BOOKMAKER_PAUSE_SECONDS", "0.35"))
    batch = build_batch(max_fixtures=max_fixtures, pause_seconds=pause_seconds)
    batch_path = Path(os.getenv("KENYA_BOOKMAKER_BATCH_FILE", "kenya_bookmaker_batch.json"))
    report_path = Path(os.getenv("KENYA_BOOKMAKER_REPORT_FILE", "kenya_bookmaker_sync.json"))
    batch_path.write_text(json.dumps({"events": batch["events"], "quotes": batch["quotes"]}, indent=2))
    report_path.write_text(json.dumps(batch["report"], indent=2))
    print(json.dumps(batch["report"], sort_keys=True))
    if not batch["quotes"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
