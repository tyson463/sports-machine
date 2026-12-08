import pytest
from fastapi.testclient import TestClient

import main
from main import app
from sports_market_store import connect, list_event_observations

client = TestClient(app)


def _event(event_id="ingest-1", observed_at="2026-12-08T18:00:00Z"):
    return {
        "event_id": event_id,
        "competition_id": "eng_premier_league",
        "sport": "football",
        "start_time": "2026-12-09T19:00:00Z",
        "home_or_player_a": "Arsenal",
        "away_or_player_b": "Chelsea",
        "status": "scheduled",
        "provider": "trusted-sync",
        "source_observed_at": observed_at,
    }


def test_ingestion_is_disabled_when_server_token_is_not_configured(monkeypatch):
    monkeypatch.delenv("SPORTS_MACHINE_INGEST_TOKEN", raising=False)
    response = client.post(
        "/sports/data/ingest/events",
        json={"events": [_event()]},
        headers={"Authorization": "Bearer any-token"},
    )
    assert response.status_code == 503


def test_ingestion_rejects_missing_or_invalid_bearer_token(monkeypatch):
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "server-secret")
    missing = client.post("/sports/data/ingest/events", json={"events": [_event()]})
    invalid = client.post(
        "/sports/data/ingest/events",
        json={"events": [_event()]},
        headers={"Authorization": "Bearer wrong-secret"},
    )
    assert missing.status_code == 401
    assert invalid.status_code == 401


def test_authenticated_ingestion_inserts_and_replays_events_idempotently(tmp_path, monkeypatch):
    path = tmp_path / "ingest.sqlite3"
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "server-secret")
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(path))
    headers = {"Authorization": "Bearer server-secret"}

    first = client.post(
        "/sports/data/ingest/events",
        json={"events": [_event(), _event("ingest-2")]},
        headers=headers,
    )
    replay = client.post(
        "/sports/data/ingest/events",
        json={"events": [_event(), _event("ingest-2")]},
        headers=headers,
    )

    assert first.status_code == 200
    assert first.json() == {
        "status": "ingested", "received": 2, "inserted": 2, "replayed": 0
    }
    assert replay.status_code == 200
    assert replay.json()["inserted"] == 0
    assert replay.json()["replayed"] == 2
    connection = connect(path)
    try:
        assert len(list_event_observations(connection, "ingest-1")) == 1
        assert len(list_event_observations(connection, "ingest-2")) == 1
    finally:
        connection.close()


def test_authenticated_ingestion_rolls_back_entire_batch_on_invalid_event(tmp_path, monkeypatch):
    path = tmp_path / "rollback.sqlite3"
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "server-secret")
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(path))
    invalid = _event("ingest-invalid")
    invalid["status"] = "unknown"
    response = client.post(
        "/sports/data/ingest/events",
        json={"events": [_event(), invalid]},
        headers={"Authorization": "Bearer server-secret"},
    )
    assert response.status_code == 422
    connection = connect(path)
    try:
        count = connection.execute(
            "SELECT COUNT(*) FROM sport_event_observations"
        ).fetchone()[0]
        assert count == 0
    finally:
        connection.close()


def test_ingestion_requires_bounded_nonempty_event_batch(monkeypatch):
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "server-secret")
    headers = {"Authorization": "Bearer server-secret"}
    assert client.post(
        "/sports/data/ingest/events", json={"events": []}, headers=headers
    ).status_code == 422
    assert client.post(
        "/sports/data/ingest/events",
        json={"events": [_event()] * 251},
        headers=headers,
    ).status_code == 413
