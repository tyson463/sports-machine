"""Ingest a downloaded Kenya bookmaker batch into the workflow's local SQLite store."""
import json
import os
from pathlib import Path

from sports_market_store import connect, record_event, record_market_quote


def ingest_batch(batch_path=None):
    path = Path(batch_path or os.getenv("KENYA_BOOKMAKER_BATCH_FILE", "kenya_bookmaker_batch.json"))
    payload = json.loads(path.read_text(encoding="utf-8"))
    events = payload.get("events") or []
    quotes = payload.get("quotes") or []
    connection = connect()
    try:
        for event in events:
            record_event(connection, event, commit=False)
        for quote in quotes:
            record_market_quote(connection, quote, commit=False)
        connection.commit()
        return {
            "status": "ingested",
            "events_received": len(events),
            "quotes_received": len(quotes),
            "markets": sorted({quote.get("market") for quote in quotes}),
        }
    finally:
        connection.close()


if __name__ == "__main__":
    report = ingest_batch()
    print(json.dumps(report, sort_keys=True))
