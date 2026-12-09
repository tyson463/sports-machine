"""Push normalized provider event observations to a protected Sports Machine API."""
import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

BATCH_SIZE = 25
MAX_ATTEMPTS = 4
EVENT_HORIZON_HOURS = 72
QUOTE_FRESHNESS_MINUTES = max(1, int(os.getenv("QUOTE_FRESHNESS_MINUTES", "360")))


def _parse_time(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return None
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _filter_current_data(events, quotes, *, now=None):
    """Keep only upcoming events and quotes fresh enough for the slip engine."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(timezone.utc)
    horizon = now + timedelta(hours=EVENT_HORIZON_HOURS)
    cutoff = now - timedelta(minutes=QUOTE_FRESHNESS_MINUTES)

    current_events = []
    event_keys = set()
    for event in events:
        start = _parse_time(event.get("start_time"))
        if start is None or not now < start <= horizon:
            continue
        key = (event["event_id"], event["provider"], event["competition_id"], event["sport"])
        current_events.append(event)
        event_keys.add(key)

    current_quotes = []
    for quote in quotes:
        key = (quote["event_id"], quote["provider"], quote["competition_id"], quote["sport"])
        captured = _parse_time(quote.get("captured_at"))
        if key in event_keys and captured is not None and cutoff <= captured <= now:
            current_quotes.append(quote)
    return current_events, current_quotes


def write_report(report):
    path = os.getenv("SPORTS_MACHINE_PUSH_REPORT", "provider_push.json")
    with open(path, "w", encoding="utf-8") as report_file:
        json.dump(report, report_file, indent=2, sort_keys=True)


def batches(items, size):
    for start in range(0, len(items), size):
        yield items[start:start + size]


def post_payload(url, token, payload):
    body = json.dumps(payload).encode("utf-8")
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


def post_batch(url, token, records, *, field):
    return post_payload(url, token, {field: records})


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

    all_events = [json.loads(row[0]) for row in event_rows]
    all_quotes = [json.loads(row[0]) for row in quote_rows]
    events, quotes = _filter_current_data(all_events, all_quotes)
    event_by_key = {}
    for event in events:
        key = (event["event_id"], event["provider"], event["competition_id"], event["sport"])
        previous = event_by_key.get(key)
        if previous is None or event.get("source_observed_at", "") > previous.get("source_observed_at", ""):
            event_by_key[key] = event

    totals = {
        "events_received": 0, "events_inserted": 0, "events_replayed": 0,
        "quotes_received": 0, "quotes_inserted": 0, "quotes_replayed": 0,
        "batches": 0,
    }
    event_endpoint = api_url + "/sports/data/ingest/events"
    for batch in batches(events, BATCH_SIZE):
        result = post_batch(event_endpoint, token, batch, field="events")
        for key in ("received", "inserted", "replayed"):
            totals[f"events_{key}"] += int(result.get(key, 0))
        totals["batches"] += 1

    quote_endpoint = api_url + "/sports/data/ingest/provider-batch"
    for quote_batch in batches(quotes, 200):
        matching_events = {}
        for quote in quote_batch:
            key = (quote["event_id"], quote["provider"], quote["competition_id"], quote["sport"])
            event = event_by_key.get(key)
            if event is None:
                raise RuntimeError(
                    "Local quote has no matching event observation: "
                    f"{quote['event_id']} / {quote['provider']} / {quote['competition_id']}"
                )
            matching_events[key] = event
        result = post_payload(quote_endpoint, token, {
            "events": list(matching_events.values()),
            "quotes": quote_batch,
        })
        totals["quotes_received"] += int(result.get("quotes_received", 0))
        totals["quotes_inserted"] += int(result.get("quotes_inserted", 0))
        totals["quotes_replayed"] += int(result.get("quotes_replayed", 0))
        totals["batches"] += 1
    report = {"status": "completed", **totals, "message": "Provider events uploaded; quotes ingested atomically with their matching event records."}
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
