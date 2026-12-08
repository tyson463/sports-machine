from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_public_candidate_api_ignores_client_claimed_model_validation():
    now = datetime.now(timezone.utc)
    event = {
        "event_id": "public-event",
        "competition_id": "eng_premier_league",
        "sport": "football",
        "start_time": (now + timedelta(hours=2)).isoformat(),
        "home_or_player_a": "Team A",
        "away_or_player_b": "Team B",
        "status": "scheduled",
    }
    quote = {
        "event_id": "public-event",
        "competition_id": "eng_premier_league",
        "sport": "football",
        "market": "1x2",
        "selection": "Team A",
        "odds": 1.8,
        "provider": "sample",
        "captured_at": now.isoformat(),
        "model_probability": 0.99,
        "model_version": "fake-v1",
        "model_status": "validated",
    }
    response = client.post(
        "/slips/markets/candidates",
        json={"event": event, "quotes": [quote]},
    )
    assert response.status_code == 200
    candidate = response.json()["candidates"][0]
    assert candidate["eligibility_status"] == "excluded"
    assert candidate["model_probability"] is None
    assert candidate["probability_source_status"] == "unavailable_or_unvalidated"
