import json

import ingest_kenya_batch_remote as remote


class _Response:
    status = 200

    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


def test_large_market_batch_is_uploaded_in_chunks(monkeypatch, tmp_path):
    batch_path = tmp_path / "batch.json"
    events = [{"event_id": "event-1"}]
    quotes = [{"event_id": "event-1", "market": "totals", "selection": f"Over {i}"} for i in range(451)]
    batch_path.write_text(json.dumps({"events": events, "quotes": quotes}))
    requests = []

    def fake_urlopen(request, timeout):
        payload = json.loads(request.data)
        requests.append((request, payload, timeout))
        return _Response({
            "status": "ingested",
            "events_received": len(payload["events"]),
            "events_inserted": len(payload["events"]),
            "events_replayed": 0,
            "quotes_received": len(payload["quotes"]),
            "quotes_inserted": len(payload["quotes"]),
            "quotes_replayed": 0,
        })

    monkeypatch.setattr(remote, "urlopen", fake_urlopen)
    monkeypatch.setenv("KENYA_BOOKMAKER_INGEST_REPORT", str(tmp_path / "report.json"))

    report = remote.push_batch(batch_path, api_url="https://example.test", token="test-token")

    assert report["status"] == "completed"
    assert report["chunks_sent"] == 3
    assert [len(payload["quotes"]) for _, payload, _ in requests] == [200, 200, 51]
    assert [len(payload["events"]) for _, payload, _ in requests] == [1, 0, 0]
    assert report["quotes_received"] == 451
    assert report["events_received"] == 1
    assert all(timeout == 120 for _, _, timeout in requests)


def test_chunk_size_cannot_exceed_api_limit(tmp_path):
    batch_path = tmp_path / "batch.json"
    batch_path.write_text(json.dumps({"events": [], "quotes": []}))
    try:
        remote.push_batch(batch_path, api_url="https://example.test", token="x", chunk_size=251)
    except ValueError as error:
        assert "between 1 and 250" in str(error)
    else:
        raise AssertionError("oversized chunk was accepted")
