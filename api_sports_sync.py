"""Controlled API-Sports football fixture ingestion."""
import json
import os
import time

from api_sports_football import ApiSportsFootball, ApiSportsRequestError
from sports_market_store import connect, record_event
from sport_market_registry import COMPETITIONS


def sync_mappings(adapter, connection, mappings, *, request_delay_seconds=0):
    if not isinstance(mappings, list):
        raise ValueError("API-Sports mappings must be a list")
    try:
        request_delay_seconds = float(request_delay_seconds)
    except (TypeError, ValueError) as exc:
        raise ValueError("request_delay_seconds must be numeric") from exc
    if request_delay_seconds < 0 or request_delay_seconds > 30:
        raise ValueError("request_delay_seconds must be between 0 and 30")
    seen = set()
    results = []
    for index, item in enumerate(mappings):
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
            if request_delay_seconds and index < len(mappings) - 1:
                time.sleep(request_delay_seconds)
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
        if request_delay_seconds and index < len(mappings) - 1:
            time.sleep(request_delay_seconds)
    return results


def main():
    mappings_raw = os.getenv("API_SPORTS_FOOTBALL_MAPPINGS", "").strip()
    mappings = json.loads(mappings_raw) if mappings_raw else []
    adapter = ApiSportsFootball()
    discovery_error = None
    try:
        discovery = adapter.discover_current_leagues()
    except ApiSportsRequestError as exc:
        # Discovery is useful metadata, but a transient failure must not prevent
        # explicitly reviewed fixture mappings or the other provider's sync.
        discovery = {
            "league_count": 0,
            "leagues": [],
            "requests_remaining": None,
        }
        discovery_error = str(exc)
    report = {
        "provider": "api_sports_football",
        "status": "discovery_error" if discovery_error and not mappings else (
            "discovery_only" if not mappings else "completed"
        ),
        "discovery_error": discovery_error,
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
            report["competition_results"] = sync_mappings(
                adapter, connection, mappings,
                request_delay_seconds=os.getenv("API_SPORTS_REQUEST_DELAY_SECONDS", "0"),
            )
            report["events_inserted"] = sum(
                row["events_inserted"] for row in report["competition_results"]
            )
            # Discovery may fail while explicitly mapped fixture calls still work.
            # Preserve the most recent quota value returned by those calls so the
            # report reflects actual fixture traffic, not only discovery metadata.
            fixture_remaining = [
                row["requests_remaining"] for row in report["competition_results"]
                if row.get("requests_remaining") is not None
            ]
            if fixture_remaining:
                report["requests_remaining"] = fixture_remaining[-1]
            if discovery_error or any(
                row["status"] == "provider_error" for row in report["competition_results"]
            ):
                report["status"] = "completed_with_errors"
            if discovery_error:
                report["message"] = (
                    "League discovery failed, but explicitly configured fixture mappings "
                    "were still attempted. See discovery_error and competition_results."
                )
        finally:
            connection.close()
    elif discovery_error:
        report["message"] = "League discovery failed and no reviewed fixture mappings were configured; no fixture requests made."
    else:
        report["message"] = "Current provider leagues discovered. No reviewed league/season mappings configured; no fixture requests made."
    with open("api_sports_sync.json", "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
    provider_error_rows = [
        {
            "competition_id": row.get("competition_id"),
            "league_id": row.get("league_id"),
            "error": row.get("error"),
        }
        for row in report["competition_results"]
        if row.get("status") == "provider_error"
    ]
    print(json.dumps({
        "provider": report["provider"],
        "status": report["status"],
        "discovery_error": report.get("discovery_error"),
        "mappings_configured": report["mappings_configured"],
        "events_inserted": report["events_inserted"],
        "provider_errors": len(provider_error_rows),
        "provider_error_details": provider_error_rows[:3],
    }, sort_keys=True))
    return 1 if report["status"] == "completed_with_errors" else 0


if __name__ == "__main__":
    raise SystemExit(main())
