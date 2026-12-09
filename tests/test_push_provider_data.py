import io
import json
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError

import push_provider_data
from sports_market_store import connect, record_event, record_market_quote


def test_push_transfers_quotes_with_matching_events_atomically(tmp_path, monkeypatch):
    database = tmp_path / "provider.sqlite3"
    connection = connect(database)
    try:
        record_event(connection, {
            "event_id": "push-event-1",
            "competition_id": "eng_premier_league",
            "sport": "football",
            "start_time": (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat(),
            "home_or_player_a": "Arsenal",
            "away_or_player_b": "Chelsea",
            "status": "scheduled",
            "provider": "the_odds_api",
            "source_observed_at": datetime.now(timezone.utc).isoformat(),
        })
        record_market_quote(connection, {
            "event_id": "push-event-1",
            "competition_id": "eng_premier_league",
            "sport": "football",
            "market": "1x2",
            "selection": "Arsenal",
            "odds": 1.9,
            "provider": "the_odds_api",
            "bookmaker": "test-book",
            "captured_at": datetime.now(timezone.utc).isoformat(),
        })
    finally:
        connection.close()

    calls = []

    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self):
            return json.dumps({
                "received": 1, "inserted": 1, "replayed": 0,
                "events_received": 1, "events_inserted": 1, "events_replayed": 0,
                "quotes_received": 1, "quotes_inserted": 1, "quotes_replayed": 0,
            }).encode()

    def fake_urlopen(request, timeout):
        calls.append((request.full_url, json.loads(request.data)))
        return Response()

    monkeypatch.setenv("SPORTS_MACHINE_API_URL", "https://example.test")
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "test-token")
    monkeypatch.setenv("SPORTS_MARKET_DB", str(database))
    monkeypatch.setattr(push_provider_data, "urlopen", fake_urlopen)

    report_path = tmp_path / "push-report.json"
    monkeypatch.setenv("SPORTS_MACHINE_PUSH_REPORT", str(report_path))
    assert push_provider_data.main() == 0
    report = json.loads(report_path.read_text())
    assert report["status"] == "completed"
    assert report["events_inserted"] == 1
    assert report["quotes_inserted"] == 1
    assert [url for url, _ in calls] == [
        "https://example.test/sports/data/ingest/events",
        "https://example.test/sports/data/ingest/provider-batch",
    ]
    assert list(calls[0][1]) == ["events"]
    assert set(calls[1][1]) == {"events", "quotes"}
    assert calls[0][1]["events"][0]["event_id"] == "push-event-1"
    assert calls[1][1]["events"][0]["event_id"] == "push-event-1"
    assert calls[1][1]["quotes"][0]["bookmaker"] == "test-book"


def test_push_skips_without_credentials_and_writes_report(tmp_path, monkeypatch):
    monkeypatch.delenv("SPORTS_MACHINE_API_URL", raising=False)
    monkeypatch.delenv("SPORTS_MACHINE_INGEST_TOKEN", raising=False)
    report_path = tmp_path / "push-report.json"
    monkeypatch.setenv("SPORTS_MACHINE_PUSH_REPORT", str(report_path))
    assert push_provider_data.main() == 0
    report = json.loads(report_path.read_text())
    assert report["status"] == "skipped"
    assert "not configured" in report["message"]



def test_push_reports_safe_server_validation_detail_without_credentials(monkeypatch):
    def rejected(request, timeout):
        raise HTTPError(
            request.full_url, 422, "Unprocessable Entity", {},
            io.BytesIO(b'{"detail":"quote references an unknown event"}'),
        )

    monkeypatch.setattr(push_provider_data, "urlopen", rejected)
    try:
        push_provider_data.post_batch(
            "https://example.test/ingest",
            "never-log-this-token",
            [{"event_id": "event-1"}],
            field="quotes",
        )
    except RuntimeError as error:
        assert "HTTP 422" in str(error)
        assert "unknown event" in str(error)
        assert "never-log-this-token" not in str(error)
    else:
        raise AssertionError("expected ingestion validation failure")
