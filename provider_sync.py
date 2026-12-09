"""Controlled multi-competition sync for The Odds API.

Configure THE_ODDS_API_KEY and THE_ODDS_API_MAPPINGS as environment secrets.
The mapping secret is a JSON list. This command never prints credentials.
"""
import json
import os

from sports_data_contracts import validate_competition_mapping, validate_event_payload
from sport_market_registry import COMPETITIONS
from sports_data_quality import assess_snapshot_quality
from sports_market_store import record_event, record_market_quote
from the_odds_api import TheOddsApi, ProviderRequestError


def sync_mappings(adapter, connection, mappings, *, discovered_sports=None, regions="uk"):
    """Validate explicit mappings, fetch one snapshot per mapping, and persist it."""
    if not isinstance(mappings, list):
        raise ValueError("provider mappings must be a list")
    discovered = {
        item["provider_sport_key"]: item
        for item in (discovered_sports if discovered_sports is not None
                     else adapter.list_sports())
    }
    results = []
    seen_competitions = set()
    seen_provider_sport_keys = set()
    for item in mappings:
        if not isinstance(item, dict):
            raise ValueError("each provider mapping must be an object")
        required = {
            "competition_id", "sport", "provider_sport_key",
            "markets", "provider_markets",
        }
        missing = sorted(required - set(item))
        if missing:
            raise ValueError(f"mapping missing fields: {', '.join(missing)}")
        competition_id = str(item["competition_id"]).strip().lower()
        if competition_id in seen_competitions:
            raise ValueError("duplicate competition mapping")
        seen_competitions.add(competition_id)

        sport_key = str(item["provider_sport_key"]).strip()
        if sport_key in seen_provider_sport_keys:
            raise ValueError("duplicate provider sport key mapping")
        seen_provider_sport_keys.add(sport_key)
        provider_sport = discovered.get(sport_key)
        if not provider_sport or provider_sport.get("active") is not True:
            raise ValueError(f"provider sport key is not active or discoverable: {sport_key}")

        mapping = validate_competition_mapping({
            "competition_id": competition_id,
            "provider": adapter.provider_id,
            "external_competition_id": sport_key,
            "sport": item["sport"],
            "markets": item["markets"],
        })
        provider_markets = item["provider_markets"]
        mapped_provider_markets = adapter.map_provider_markets(
            mapping["sport"], provider_markets
        )
        if set(mapped_provider_markets) != set(mapping["markets"]):
            raise ValueError(
                "provider_markets must map exactly to the configured internal markets"
            )

        if getattr(adapter, "last_requests_remaining", None) == 0:
            results.append({
                "competition_id": competition_id,
                "provider_sport_key": sport_key,
                "status": "skipped_quota_exhausted",
                "events_received": 0,
                "events_inserted": 0,
                "quotes_received": 0,
                "quotes_inserted": 0,
            })
            continue

        try:
            snapshot = adapter.fetch_odds(
                sport_key=sport_key,
                competition_id=mapping["competition_id"],
                sport=mapping["sport"],
                regions=regions,
                markets=provider_markets,
            )
        except ProviderRequestError as exc:
            results.append({
                "competition_id": competition_id,
                "provider_sport_key": sport_key,
                "status": "provider_error",
                "error": str(exc),
                "events_received": 0,
                "events_inserted": 0,
                "quotes_received": 0,
                "quotes_inserted": 0,
                "rejected_quote_count": 0,
            })
            continue
        allowed_markets = set(mapping["markets"])
        snapshot["quotes"] = [
            quote for quote in snapshot["quotes"]
            if quote["market"] in allowed_markets
        ]
        snapshot["quote_count"] = len(snapshot["quotes"])
        quality = assess_snapshot_quality(snapshot)
        if quality["status"] == "REJECT":
            results.append({
                "competition_id": competition_id,
                "status": "rejected",
                "quality": quality,
                "events_inserted": 0,
                "quotes_inserted": 0,
            })
            continue

        try:
            event_results = [
                record_event(connection, event, commit=False)
                for event in snapshot["events"]
            ]
            quote_results = [
                record_market_quote(connection, quote, commit=False)
                for quote in snapshot["quotes"]
            ]
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        results.append({
            "competition_id": competition_id,
            "provider_sport_key": sport_key,
            "status": "ingested" if quality["status"] == "ACCEPT" else "ingested_with_review",
            "quality": quality,
            "events_received": len(snapshot["events"]),
            "quotes_received": len(snapshot["quotes"]),
            "rejected_quote_count": snapshot.get("rejected_quote_count", 0),
            "requests_remaining": getattr(adapter, "last_requests_remaining", None),
            "events_inserted": sum(row["inserted"] for row in event_results),
            "quotes_inserted": sum(row["inserted"] for row in quote_results),
        })
    return results



def sync_event_mappings(adapter, connection, mappings, *, discovered_sports=None):
    """Ingest fixtures for explicitly mapped competitions, even without odds."""
    if not isinstance(mappings, list):
        raise ValueError("event mappings must be a list")
    discovered = {
        item["provider_sport_key"]: item
        for item in (discovered_sports if discovered_sports is not None
                     else adapter.list_sports())
    }
    results = []
    seen_competitions = set()
    seen_provider_keys = set()
    for item in mappings:
        if not isinstance(item, dict):
            raise ValueError("each event mapping must be an object")
        required = {"competition_id", "sport", "provider_sport_key"}
        missing = sorted(required - set(item))
        if missing:
            raise ValueError(f"event mapping missing fields: {', '.join(missing)}")
        competition_id = str(item["competition_id"]).strip().lower()
        sport = str(item["sport"]).strip().lower()
        sport_key = str(item["provider_sport_key"]).strip()
        if competition_id in seen_competitions:
            raise ValueError("duplicate event competition mapping")
        if sport_key in seen_provider_keys:
            raise ValueError("duplicate event provider sport key mapping")
        seen_competitions.add(competition_id)
        seen_provider_keys.add(sport_key)
        competition = COMPETITIONS.get(competition_id)
        if competition is None or competition["sport"] != sport:
            raise ValueError("event mapping competition and sport do not match registry")
        provider_sport = discovered.get(sport_key)
        if not provider_sport or provider_sport.get("active") is not True:
            raise ValueError(f"provider sport key is not active or discoverable: {sport_key}")

        try:
            snapshot = adapter.fetch_events(
                sport_key=sport_key, competition_id=competition_id, sport=sport
            )
        except ProviderRequestError as exc:
            results.append({
                "competition_id": competition_id,
                "provider_sport_key": sport_key,
                "status": "provider_error",
                "error": str(exc),
                "events_received": 0,
                "events_inserted": 0,
            })
            continue
        events = snapshot["events"]
        try:
            inserted = [
                record_event(connection, event, commit=False)
                for event in events
            ]
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        results.append({
            "competition_id": competition_id,
            "provider_sport_key": sport_key,
            "status": "events_ingested",
            "events_received": len(events),
            "events_inserted": sum(row["inserted"] for row in inserted),
        })
    return results


def main():
    from sports_market_store import connect

    adapter = TheOddsApi()
    mappings_raw = os.getenv("THE_ODDS_API_MAPPINGS", "").strip()
    mappings = json.loads(mappings_raw) if mappings_raw else []
    event_mappings_raw = os.getenv("THE_ODDS_API_EVENT_MAPPINGS", "").strip()
    event_mappings = json.loads(event_mappings_raw) if event_mappings_raw else []
    regions = os.getenv("THE_ODDS_API_REGIONS", "uk").strip() or "uk"
    discovered = adapter.list_sports()
    if not mappings and not event_mappings:
        report = {
            "provider": adapter.provider_id,
            "status": "discovery_only",
            "discovered_sports": discovered,
            "message": "No explicit competition mappings configured; no odds were requested.",
        }
        with open("provider_discovery.json", "w", encoding="utf-8") as report_file:
            json.dump(report, report_file, indent=2, sort_keys=True)
        print(json.dumps({
            "provider": adapter.provider_id,
            "status": "discovery_only",
            "sports_discovered": len(discovered),
            "mapping_required": True,
        }, sort_keys=True))
        return 0

    connection = connect()
    try:
        event_results = sync_event_mappings(
            adapter, connection, event_mappings, discovered_sports=discovered
        ) if event_mappings else []
        results = sync_mappings(
            adapter, connection, mappings, discovered_sports=discovered,
            regions=regions,
        ) if mappings else []
        has_provider_errors = any(
            row.get("status") == "provider_error"
            for row in event_results + results
        )
        has_rejections = any(row.get("status") == "rejected" for row in results)
        run_status = (
            "completed_with_errors" if has_provider_errors or has_rejections else
            "events_only_no_odds_mappings" if event_mappings and not mappings else
            "completed"
        )
        report = {
            "provider": adapter.provider_id,
            "status": run_status,
            "sports_discovered": len(discovered),
            "discovered_sports": discovered,
            "mappings_configured": len(mappings),
            "event_mappings_configured": len(event_mappings),
            "odds_regions": regions,
            "requests_remaining": getattr(adapter, "last_requests_remaining", None),
            "quota_exhausted": getattr(adapter, "last_requests_remaining", None) == 0,
            "event_competition_results": event_results,
            "event_only_events_inserted": sum(row.get("events_inserted", 0) for row in event_results),
            "competition_results": results,
            "events_inserted": sum(row.get("events_inserted", 0) for row in results),
            "quotes_inserted": sum(row.get("quotes_inserted", 0) for row in results),
            "competitions_rejected": sum(row.get("status") == "rejected" for row in results),
            "provider_errors": sum(
                row.get("status") == "provider_error"
                for row in event_results + results
            ),
        }
        with open("provider_discovery.json", "w", encoding="utf-8") as report_file:
            json.dump(report, report_file, indent=2, sort_keys=True)
        print(json.dumps({
            "provider": adapter.provider_id,
            "status": run_status,
            "sports_discovered": len(discovered),
            "mappings_configured": len(mappings),
            "event_mappings_configured": len(event_mappings),
            "event_only_events_inserted": report["event_only_events_inserted"],
            "events_inserted": report["events_inserted"] + report["event_only_events_inserted"],
            "quotes_inserted": report["quotes_inserted"],
            "competitions_rejected": report["competitions_rejected"],
            "provider_errors": report["provider_errors"],
        }, sort_keys=True))
        return 2 if report["competitions_rejected"] else 0
    finally:
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
