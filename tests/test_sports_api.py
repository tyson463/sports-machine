from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_sports_api_exposes_catalogue_and_honest_coverage():
    sports = client.get("/sports")
    assert sports.status_code == 200
    assert {item["id"] for item in sports.json()} >= {"football", "basketball", "tennis"}

    coverage = client.get("/sports/coverage")
    assert coverage.status_code == 200
    assert coverage.json()["competitions_registered"] >= 25
    assert "not data-feed coverage" in coverage.json()["warning"]


def test_competition_filters_and_unknown_ids():
    response = client.get("/sports/competitions", params={"sport": "basketball"})
    assert response.status_code == 200
    assert response.json()
    assert all(item["sport"] == "basketball" for item in response.json())

    assert client.get("/sports/competitions/not-real").status_code == 404
    assert client.get("/sports/competitions", params={"status": "guaranteed"}).status_code == 422


def test_provider_contract_validation_endpoints():
    mapping = {
        "competition_id": "nba",
        "provider": "sample",
        "external_competition_id": "nba",
        "sport": "basketball",
        "markets": ["moneyline", "spread"],
    }
    response = client.post("/sports/contracts/competition-mapping/validate", json=mapping)
    assert response.status_code == 200
    assert response.json()["status"] == "mapping_valid"

    event = {
        "event_id": "game-1",
        "competition_id": "nba",
        "sport": "basketball",
        "start_time": "2026-12-09T19:00:00Z",
        "home_or_player_a": "Team A",
        "away_or_player_b": "Team B",
        "status": "scheduled",
    }
    response = client.post("/sports/contracts/event/validate", json=event)
    assert response.status_code == 200
    assert response.json()["participant_a"] == "Team A"

    quote = {
        "event_id": "game-1",
        "competition_id": "nba",
        "sport": "basketball",
        "market": "moneyline",
        "selection": "Team A",
        "odds": 1.8,
        "provider": "sample",
        "captured_at": "2026-12-08T16:00:00Z",
    }
    response = client.post("/sports/contracts/market-quote/validate", json=quote)
    assert response.status_code == 200
    assert response.json()["status"] == "structurally_valid"


def test_provider_contract_endpoints_reject_invalid_payloads():
    response = client.post("/sports/contracts/event/validate", json={"event_id": "incomplete"})
    assert response.status_code == 422
    response = client.post("/sports/contracts/market-quote/validate", json={
        "event_id": "game-1",
        "competition_id": "nba",
        "sport": "basketball",
        "market": "both_teams_to_score",
        "selection": "yes",
        "odds": 2.0,
        "provider": "sample",
        "captured_at": "2026-12-08T16:00:00Z",
    })
    assert response.status_code == 422
