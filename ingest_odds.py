"""One-shot, explicitly configured odds ingestion command.

Example:
  THE_ODDS_API_KEY=... python ingest_odds.py --sport-key basketball_nba \
      --competition-id nba --sport basketball --markets h2h,spreads

This command does not schedule itself. Provider keys belong in environment
secrets, never command-line arguments or source files.
"""
import argparse
import json

from sports_data_quality import assess_snapshot_quality
from sports_market_store import connect, record_event, record_market_quote
from the_odds_api import TheOddsApi


def ingest(adapter, connection, *, sport_key, competition_id, sport, regions, markets):
    """Fetch, quality-check and append one provider snapshot."""
    snapshot = adapter.fetch_odds(
        sport_key=sport_key,
        competition_id=competition_id,
        sport=sport,
        regions=regions,
        markets=markets,
    )
    quality = assess_snapshot_quality(snapshot)
    if quality["status"] == "REJECT":
        return {
            "provider": snapshot.get("provider"),
            "status": "rejected",
            "quality": quality,
            "events_inserted": 0,
            "quotes_inserted": 0,
        }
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
    return {
        "provider": snapshot["provider"],
        "events_received": snapshot["event_count"],
        "quotes_received": snapshot["quote_count"],
        "events_inserted": sum(item["inserted"] for item in event_results),
        "quotes_inserted": sum(item["inserted"] for item in quote_results),
        "quality": quality,
        "status": "ingested" if quality["status"] == "ACCEPT" else "ingested_with_review",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Fetch and store one odds snapshot")
    parser.add_argument("--sport-key", required=True, help="Exact provider sport key")
    parser.add_argument("--competition-id", required=True, help="Audited internal competition ID")
    parser.add_argument("--sport", required=True, help="Registered sport ID")
    parser.add_argument("--regions", default="us")
    parser.add_argument("--markets", default=None, help="Comma-separated provider market keys")
    args = parser.parse_args(argv)
    markets = [item.strip() for item in args.markets.split(",")] if args.markets else None

    adapter = TheOddsApi()
    connection = connect()
    try:
        result = ingest(
            adapter,
            connection,
            sport_key=args.sport_key,
            competition_id=args.competition_id,
            sport=args.sport,
            regions=args.regions,
            markets=markets,
        )
        print(json.dumps(result, sort_keys=True))
        return 0 if result["status"] != "rejected" else 2
    finally:
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
