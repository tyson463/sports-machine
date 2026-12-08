import pytest
from fastapi.testclient import TestClient

import main
from main import app
from sports_market_store import connect, list_event_observations, list_market_quotes, record_event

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



def _quote(event_id="ingest-quote-1", captured_at="2026-12-08T18:00:00Z"):
    return {
        "event_id": event_id,
        "competition_id": "eng_premier_league",
        "sport": "football",
        "market": "1x2",
        "selection": "Arsenal",
        "odds": 1.85,
        "provider": "the_odds_api",
        "bookmaker": "test-book",
        "captured_at": captured_at,
    }


def test_authenticated_quote_ingestion_inserts_and_replays_idempotently(tmp_path, monkeypatch):
    path = tmp_path / "quote-ingest.sqlite3"
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "server-secret")
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(path))
    seed = connect(path)
    try:
        record_event(seed, {
            "event_id": "ingest-quote-1",
            "competition_id": "eng_premier_league",
            "sport": "football",
            "start_time": "2026-12-09T19:00:00Z",
            "home_or_player_a": "Arsenal",
            "away_or_player_b": "Chelsea",
            "status": "scheduled",
            "provider": "the_odds_api",
            "source_observed_at": "2026-12-08T18:00:00Z",
        })
        record_event(seed, {
            "event_id": "ingest-quote-2",
            "competition_id": "eng_premier_league",
            "sport": "football",
            "start_time": "2026-12-09T19:00:00Z",
            "home_or_player_a": "Liverpool",
            "away_or_player_b": "Everton",
            "status": "scheduled",
            "provider": "the_odds_api",
            "source_observed_at": "2026-12-08T18:00:00Z",
        })
    finally:
        seed.close()
    headers = {"Authorization": "Bearer server-secret"}

    first = client.post(
        "/sports/data/ingest/quotes",
        json={"quotes": [_quote(), _quote("ingest-quote-2")]},
        headers=headers,
    )
    replay = client.post(
        "/sports/data/ingest/quotes",
        json={"quotes": [_quote(), _quote("ingest-quote-2")]},
        headers=headers,
    )
    assert first.status_code == 200, first.json()
    assert first.json()["inserted"] == 2
    assert replay.status_code == 200
    assert replay.json()["replayed"] == 2

    connection = connect(path)
    try:
        assert len(list_market_quotes(connection, "ingest-quote-1")) == 1
    finally:
        connection.close()


def test_quote_ingestion_rejects_missing_auth_and_rolls_back_invalid_batch(tmp_path, monkeypatch):
    path = tmp_path / "quote-rollback.sqlite3"
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "server-secret")
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(path))
    assert client.post(
        "/sports/data/ingest/quotes", json={"quotes": [_quote()]}
    ).status_code == 401

    invalid = _quote("bad-quote")
    invalid["odds"] = 1
    response = client.post(
        "/sports/data/ingest/quotes",
        json={"quotes": [_quote(), invalid]},
        headers={"Authorization": "Bearer server-secret"},
    )
    assert response.status_code == 422
    connection = connect(path)
    try:
        assert connection.execute(
            "SELECT COUNT(*) FROM sport_market_quotes"
        ).fetchone()[0] == 0
    finally:
        connection.close()


def test_quote_ingestion_requires_bounded_nonempty_batch(monkeypatch):
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "server-secret")
    headers = {"Authorization": "Bearer server-secret"}
    assert client.post(
        "/sports/data/ingest/quotes", json={"quotes": []}, headers=headers
    ).status_code == 422
    assert client.post(
        "/sports/data/ingest/quotes",
        json={"quotes": [_quote()] * 251},
        headers=headers,
    ).status_code == 413



def test_quote_ingestion_rejects_orphan_or_cross_provider_quote(tmp_path, monkeypatch):
    path = tmp_path / "orphan-quote.sqlite3"
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "server-secret")
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(path))
    connection = connect(path)
    try:
        record_event(connection, {
            "event_id": "known-event",
            "competition_id": "eng_premier_league",
            "sport": "football",
            "start_time": "2026-12-09T19:00:00Z",
            "home_or_player_a": "Arsenal",
            "away_or_player_b": "Chelsea",
            "status": "scheduled",
            "provider": "api_sports_football",
            "source_observed_at": "2026-12-08T18:00:00Z",
        })
    finally:
        connection.close()

    response = client.post(
        "/sports/data/ingest/quotes",
        json={"quotes": [_quote("unknown-event")]},
        headers={"Authorization": "Bearer server-secret"},
    )
    assert response.status_code == 422
    assert "same provider" in response.json()["detail"]



def test_provider_batch_atomically_ingests_matching_events_and_quotes(tmp_path, monkeypatch):
    path = tmp_path / "atomic-provider-batch.sqlite3"
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "server-secret")
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(path))
    event = {
        "event_id": "atomic-event-1",
        "competition_id": "eng_premier_league",
        "sport": "football",
        "start_time": "2026-12-10T19:00:00Z",
        "home_or_player_a": "Arsenal",
        "away_or_player_b": "Chelsea",
        "status": "scheduled",
        "provider": "the_odds_api",
        "source_observed_at": "2026-12-09T10:00:00Z",
    }
    quote = _quote("atomic-event-1", "2026-12-09T10:00:00Z")
    headers = {"Authorization": "Bearer server-secret"}
    first = client.post(
        "/sports/data/ingest/provider-batch",
        json={"events": [event], "quotes": [quote]},
        headers=headers,
    )
    replay = client.post(
        "/sports/data/ingest/provider-batch",
        json={"events": [event], "quotes": [quote]},
        headers=headers,
    )
    assert first.status_code == 200, first.json()
    assert first.json()["events_inserted"] == 1
    assert first.json()["quotes_inserted"] == 1
    assert replay.status_code == 200
    assert replay.json()["events_replayed"] == 1
    assert replay.json()["quotes_replayed"] == 1

    invalid_event = dict(event, event_id="atomic-rollback-event")
    invalid_quote = _quote("atomic-rollback-event", "2026-12-09T10:00:00Z")
    invalid_quote["odds"] = 1
    rejected = client.post(
        "/sports/data/ingest/provider-batch",
        json={"events": [invalid_event], "quotes": [invalid_quote]},
        headers=headers,
    )
    assert rejected.status_code == 422
    connection = connect(path)
    try:
        assert not list_event_observations(connection, "atomic-rollback-event")
        assert not list_market_quotes(connection, "atomic-rollback-event")
    finally:
        connection.close()
