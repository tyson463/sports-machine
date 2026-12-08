"""Controlled API-Sports football fixture ingestion."""
import json
import os

from api_sports_football import ApiSportsFootball, ApiSportsRequestError
from sports_market_store import connect, record_event
from sport_market_registry import COMPETITIONS


def sync_mappings(adapter, connection, mappings):
    if not isinstance(mappings, list):
        raise ValueError("API-Sports mappings must be a list")
    seen = set()
    results = []
    for item in mappings:
        if not isinstance(item, dict):
            raise ValueError("each API-Sports mapping must be an object")
        required = {"competition_id", "league_id", "season"}
        missing = sorted(required - set(item))
        if missing:
            raise ValueError(f"API-Sports mapping missing fields: {', '.join(missing)}")
        competition_id = str(item["competition_id"]).strip().lower()
        competition = COMPETITIONS.get(competition_id)
        if competition is None or competition["sport"] != "football":
            raise ValueError("API-Sports football mapping must reference a registered football competition")
        if competition_id in seen:
            raise ValueError("duplicate API-Sports competition mapping")
        seen.add(competition_id)
        try:
            snapshot = adapter.fetch_fixtures(
                competition_id=competition_id,
                league_id=item["league_id"],
                season=item["season"],
                window=item.get("window", "next"),
                window_count=item.get("window_count", 20),
            )
        except ApiSportsRequestError as exc:
            results.append({
                "competition_id": competition_id,
                "league_id": int(item["league_id"]),
                "season": int(item["season"]),
                "status": "provider_error",
                "error": str(exc),
                "events_received": 0,
                "events_inserted": 0,
            })
            continue
        try:
            inserted = [record_event(connection, event, commit=False) for event in snapshot["events"]]
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        results.append({
            "competition_id": competition_id,
            "league_id": int(item["league_id"]),
            "season": int(item["season"]),
            "window": str(item.get("window", "next")),
            "window_count": int(item["window_count"]) if item.get("window") in {"next", "last"} else None,
            "status": "events_ingested",
            "events_received": len(snapshot["events"]),
            "events_inserted": sum(row["inserted"] for row in inserted),
            "requests_remaining": snapshot.get("requests_remaining"),
        })
    return results


def main():
    mappings_raw = os.getenv("API_SPORTS_FOOTBALL_MAPPINGS", "").strip()
    mappings = json.loads(mappings_raw) if mappings_raw else []
    adapter = ApiSportsFootball()
    discovery = adapter.discover_current_leagues()
    report = {
        "provider": "api_sports_football",
        "status": "discovery_only" if not mappings else "completed",
        "mappings_configured": len(mappings),
        "league_count": discovery["league_count"],
        "available_current_leagues": discovery["leagues"],
        "requests_remaining": discovery.get("requests_remaining"),
        "competition_results": [],
        "events_inserted": 0,
    }
    if mappings:
        connection = connect()
        try:
            report["competition_results"] = sync_mappings(adapter, connection, mappings)
            report["events_inserted"] = sum(
                row["events_inserted"] for row in report["competition_results"]
            )
            if any(row["status"] == "provider_error" for row in report["competition_results"]):
                report["status"] = "completed_with_errors"
        finally:
            connection.close()
    else:
        report["message"] = "Current provider leagues discovered. No reviewed league/season mappings configured; no fixture requests made."
    with open("api_sports_sync.json", "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
    print(json.dumps({
        "provider": report["provider"],
        "status": report["status"],
        "mappings_configured": report["mappings_configured"],
        "events_inserted": report["events_inserted"],
        "provider_errors": sum(row.get("status") == "provider_error" for row in report["competition_results"]),
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
