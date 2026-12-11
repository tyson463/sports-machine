"""Upload large Kenya bookmaker batches to the production ingest API in safe chunks."""
import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

DEFAULT_CHUNK_SIZE = 200


def push_batch(batch_path=None, *, api_url=None, token=None, chunk_size=DEFAULT_CHUNK_SIZE):
    batch_file = Path(batch_path or os.getenv("KENYA_BOOKMAKER_BATCH_FILE", "kenya_bookmaker_batch.json"))
    api_url = (api_url or os.getenv("SPORTS_MACHINE_API_URL") or "").rstrip("/")
    token = token or os.getenv("SPORTS_MACHINE_INGEST_TOKEN")
    if not api_url or not token:
        raise ValueError("SPORTS_MACHINE_API_URL and SPORTS_MACHINE_INGEST_TOKEN are required")
    if not isinstance(chunk_size, int) or isinstance(chunk_size, bool) or chunk_size < 1 or chunk_size > 250:
        raise ValueError("chunk_size must be between 1 and 250")

    batch = json.loads(batch_file.read_text(encoding="utf-8"))
    events = batch.get("events") or []
    quotes = batch.get("quotes") or []
    chunks = [quotes[index:index + chunk_size] for index in range(0, len(quotes), chunk_size)]
    if not chunks:
        chunks = [[]]

    totals = {
        "events_received": 0, "events_inserted": 0, "events_replayed": 0,
        "quotes_received": 0, "quotes_inserted": 0, "quotes_replayed": 0,
    }
    receipts = []
    endpoint = api_url + "/sports/data/ingest/provider-batch"
    for index, quote_chunk in enumerate(chunks):
        payload = {
            "events": events if index == 0 else [],
            "quotes": quote_chunk,
        }
        request = Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=120) as response:
                status = response.status
                result = json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            body = error.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"Production ingest chunk {index + 1}/{len(chunks)} failed with HTTP {error.code}: {body[:500]}"
            ) from error
        except URLError as error:
            raise RuntimeError(
                f"Production ingest chunk {index + 1}/{len(chunks)} failed: {error.reason}"
            ) from error
        if status != 200 or result.get("status") not in {"ingested", "completed"}:
            raise RuntimeError(
                f"Production ingest chunk {index + 1}/{len(chunks)} returned HTTP {status}: {str(result)[:500]}"
            )
        for key in totals:
            totals[key] += int(result.get(key, 0) or 0)
        receipts.append({"chunk": index + 1, "quotes_sent": len(quote_chunk), "status": result.get("status")})

    report = {
        "status": "completed",
        "chunks_sent": len(chunks),
        "chunk_size": chunk_size,
        "markets": sorted({quote.get("market") for quote in quotes}),
        **totals,
        "receipts": receipts,
    }
    output = Path(os.getenv("KENYA_BOOKMAKER_INGEST_REPORT", "kenya_bookmaker_ingest_result.json"))
    output.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    return report


if __name__ == "__main__":
    print(json.dumps(push_batch(), sort_keys=True))
