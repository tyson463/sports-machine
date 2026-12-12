"""Manually ingest ESPN final scores into the append-only results tracker.

This command is intentionally opt-in. It performs no scheduled work, makes no
paid-provider calls, and writes only to the SQLite path supplied by the caller
(or SPORTS_MACHINE_RESULTS_DB).
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3

from espn_score_api import fetch_espn_scores
from results_tracker import ingest_score_feed


DEFAULT_DB = "sports_machine_results.sqlite3"


def run_ingestion(*, sport_key, db_path, days_from=3, now=None, fetcher=None):
    """Fetch one ESPN scoreboard feed and append its completed observations."""
    if not isinstance(sport_key, str) or not sport_key.strip():
        raise ValueError("sport_key is required")
    if isinstance(days_from, bool) or not isinstance(days_from, int) or not 1 <= days_from <= 3:
        raise ValueError("days_from must be an integer between 1 and 3")
    fetcher = fetcher or fetch_espn_scores
    feed = fetcher(sport_key=sport_key.strip(), days_from=days_from, now=now)
    if not isinstance(feed, dict):
        raise ValueError("score provider returned an invalid feed")
    if feed.get("provider") != "espn" or feed.get("sport_key") != sport_key.strip():
        raise ValueError("score feed provider or sport key does not match the request")
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path))
    connection.row_factory = sqlite3.Row
    try:
        counts = ingest_score_feed(connection, feed)
    finally:
        connection.close()
    return {
        "status": "completed",
        "provider": feed.get("provider"),
        "sport_key": feed.get("sport_key"),
        "fetched_at": feed.get("fetched_at"),
        "database": str(path),
        **counts,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sport-key", required=True, help="Explicit ESPN mapping key, e.g. soccer_epl")
    parser.add_argument("--days-from", type=int, default=3, choices=(1, 2, 3))
    parser.add_argument(
        "--db",
        default=os.environ.get("SPORTS_MACHINE_RESULTS_DB", DEFAULT_DB),
        help="SQLite results database path (default: SPORTS_MACHINE_RESULTS_DB or %(default)s)",
    )
    args = parser.parse_args(argv)
    report = run_ingestion(
        sport_key=args.sport_key,
        db_path=args.db,
        days_from=args.days_from,
        now=datetime.now(timezone.utc),
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    return report


if __name__ == "__main__":
    main()
