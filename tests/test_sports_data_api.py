from fastapi.testclient import TestClient

import main
from main import app
from sports_market_store import connect, record_event, record_market_quote

client = TestClient(app)


def _seed_database(path):
    connection = connect(path)
    record_event(connection, {
        "event_id": "nba-api-1",
        "competition_id": "nba",
        "sport": "basketball",
        "start_time": "2026-12-09T19:00:00Z",
        "home_or_player_a": "Boston",
        "away_or_player_b": "New York",
        "status": "scheduled",
        "provider": "test-feed",
        "source_observed_at": "2026-12-08T16:00:00Z",
    })
    record_market_quote(connection, {
        "event_id": "nba-api-1",
        "competition_id": "nba",
        "sport": "basketball",
        "market": "moneyline",
        "selection": "Boston",
        "odds": 1.8,
        "provider": "test-feed",
        "captured_at": "2026-12-08T16:01:00Z",
    })
    return connection


def test_sports_data_read_apis_expose_observations_and_storage_health(tmp_path, monkeypatch):
    path = tmp_path / "api-sports.sqlite3"
    seed = _seed_database(path)
    seed.close()
    monkeypatch.setattr(
        main, "connect_sports_market_db", lambda: connect(path)
    )

    observations = client.get(
        "/sports/data/events/nba-api-1/observations"
    )
    quotes = client.get("/sports/data/events/nba-api-1/quotes?market=moneyline")
    health = client.get("/sports/data/health")

    assert observations.status_code == 200
    assert observations.json()[0]["event_id"] == "nba-api-1"
    assert quotes.status_code == 200
    assert quotes.json()[0]["odds"] == 1.8
    assert health.status_code == 200
    assert health.json()["event_observations"] == 1
    assert health.json()["market_quotes"] == 1
    assert health.json()["competitions_with_events"] == 1


def test_sports_data_read_apis_validate_limits(tmp_path, monkeypatch):
    monkeypatch.setattr(
        main, "connect_sports_market_db", lambda: connect(tmp_path / "limits.sqlite3")
    )
    response = client.get(
        "/sports/data/events/nba-api-1/observations?limit=0"
    )
    assert response.status_code == 422


def test_provider_coverage_distinguishes_observed_odds_from_unconnected_leagues(tmp_path, monkeypatch):
    path = tmp_path / "coverage.sqlite3"
    seed = _seed_database(path)
    seed.close()
    monkeypatch.setattr(
        main, "connect_sports_market_db", lambda: connect(path)
    )

    response = client.get("/sports/data/coverage")
    assert response.status_code == 200
    coverage = {row["competition_id"]: row for row in response.json()}
    assert coverage["nba"]["provider_data_status"] == "ODDS_AVAILABLE"
    assert coverage["nba"]["bookmakers_observed"] == 0
    assert coverage["eng_premier_league"]["provider_data_status"] == "NOT_CONNECTED"
    assert coverage["nba"]["model_validation"] == "not_tested"


def test_market_movement_api_compares_same_bookmaker_and_line(tmp_path, monkeypatch):
    path = tmp_path / "movement.sqlite3"
    connection = connect(path)
    for odds, captured_at in [
        (1.95, "2026-12-08T15:00:00Z"),
        (1.85, "2026-12-08T16:00:00Z"),
    ]:
        record_market_quote(connection, {
            "event_id": "movement-event",
            "competition_id": "nba",
            "sport": "basketball",
            "market": "spread",
            "selection": "Boston",
            "odds": odds,
            "provider": "test-feed",
            "bookmaker": "book-a",
            "point": -3.5,
            "captured_at": captured_at,
        })
    connection.close()
    monkeypatch.setattr(
        main, "connect_sports_market_db", lambda: connect(path)
    )

    response = client.get(
        "/sports/data/events/movement-event/movement?market=spread&bookmaker=book-a&point=-3.5"
    )
    assert response.status_code == 200
    movement = response.json()[0]
    assert movement["direction"] == "SHORTENING"
    assert movement["observation_count"] == 2
    assert movement["bookmaker"] == "book-a"
    assert movement["point"] == "-3.5"
