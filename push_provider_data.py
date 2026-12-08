"""Push normalized provider event observations to a protected Sports Machine API."""
import json
import os
import sqlite3
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

BATCH_SIZE = 25
MAX_ATTEMPTS = 4


def write_report(report):
    path = os.getenv("SPORTS_MACHINE_PUSH_REPORT", "provider_push.json")
    with open(path, "w", encoding="utf-8") as report_file:
        json.dump(report, report_file, indent=2, sort_keys=True)


def batches(items, size):
    for start in range(0, len(items), size):
        yield items[start:start + size]


def post_batch(url, token, records, *, field):
    body = json.dumps({field: records}).encode("utf-8")
    request = Request(
        url,
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    for attempt in range(MAX_ATTEMPTS):
        try:
            with urlopen(request, timeout=45) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            if error.code not in (408, 429, 500, 502, 503, 504, 520, 522, 524) or attempt == MAX_ATTEMPTS - 1:
                try:
                    detail = error.read(500).decode("utf-8", errors="replace").strip()
                except Exception:
                    detail = ""
                suffix = f": {detail[:400]}" if detail else ""
                endpoint = url.partition("://")[2].split("/", 1)[-1]
                raise RuntimeError(
                    f"Ingestion API {endpoint} returned HTTP {error.code}{suffix}"
                ) from None
        except (URLError, TimeoutError):
            if attempt == MAX_ATTEMPTS - 1:
                raise RuntimeError("Could not reach the ingestion API after retries") from None
        time.sleep(2 ** attempt)


def main():
    api_url = os.getenv("SPORTS_MACHINE_API_URL", "").strip().rstrip("/")
    token = os.getenv("SPORTS_MACHINE_INGEST_TOKEN", "")
    db_path = os.getenv("SPORTS_MARKET_DB", "sports_market_data.sqlite3")
    if not api_url or not token:
        report = {
            "status": "skipped",
            "events_received": 0, "events_inserted": 0, "events_replayed": 0,
            "quotes_received": 0, "quotes_inserted": 0, "quotes_replayed": 0,
            "batches": 0,
            "message": "API URL or shared ingestion token is not configured; no transfer was attempted.",
        }
        write_report(report)
        print("Ingestion push skipped: API URL or shared token is not configured.")
        return 0
    if not os.path.isfile(db_path):
        raise RuntimeError(f"Provider database not found: {db_path}")

    connection = sqlite3.connect(db_path)
    try:
        event_rows = connection.execute(
            "SELECT payload_json FROM sport_event_observations ORDER BY id"
        ).fetchall()
        quote_rows = connection.execute(
            "SELECT payload_json FROM sport_market_quotes ORDER BY id"
        ).fetchall()
    finally:
        connection.close()

    datasets = [
        ("events", "/sports/data/ingest/events", event_rows),
        ("quotes", "/sports/data/ingest/quotes", quote_rows),
    ]
    totals = {
        "events_received": 0, "events_inserted": 0, "events_replayed": 0,
        "quotes_received": 0, "quotes_inserted": 0, "quotes_replayed": 0,
        "batches": 0,
    }
    for field, path, rows in datasets:
        endpoint = api_url + path
        for batch in batches([json.loads(row[0]) for row in rows], BATCH_SIZE):
            result = post_batch(endpoint, token, batch, field=field)
            for key in ("received", "inserted", "replayed"):
                totals[f"{field}_{key}"] += int(result.get(key, 0))
            totals["batches"] += 1
    report = {"status": "completed", **totals, "message": "Provider event and quote transfer completed."}
    write_report(report)
    print(
        "Provider ingestion push complete: "
        f"{totals['events_received']} events ({totals['events_inserted']} inserted, "
        f"{totals['events_replayed']} replayed); "
        f"{totals['quotes_received']} quotes ({totals['quotes_inserted']} inserted, "
        f"{totals['quotes_replayed']} replayed) across {totals['batches']} batches."
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        write_report({
            "status": "failed",
            "events_received": 0, "events_inserted": 0, "events_replayed": 0,
            "quotes_received": 0, "quotes_inserted": 0, "quotes_replayed": 0,
            "batches": 0,
            "message": str(error),
        })
        print(f"Provider ingestion push failed: {error}", file=sys.stderr)
        raise SystemExit(1)
