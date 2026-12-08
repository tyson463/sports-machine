from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_public_optimizer_rejects_untrusted_client_supplied_candidates():
    response = client.post("/slips/markets/optimize", json={
        "candidates": [{
            "candidate_id": "forged-candidate",
            "event_id": "event-1",
            "odds": 1.5,
            "model_probability": 0.99,
            "eligibility_status": "eligible",
        }],
        "objective": {"mode": "both"},
    })
    assert response.status_code == 503
    assert "trusted candidate storage" in response.json()["detail"]
