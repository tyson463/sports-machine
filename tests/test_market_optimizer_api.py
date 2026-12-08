from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def _candidate(candidate_id, event_id, probability=0.65, odds=1.9):
    return {
        "candidate_id": candidate_id,
        "event_id": event_id,
        "odds": odds,
        "model_probability": probability,
        "eligibility_status": "eligible",
    }


def test_market_optimizer_api_returns_both_unapproved_proposal_modes():
    response = client.post("/slips/markets/optimize", json={
        "candidates": [
            _candidate("c1", "event-1"),
            _candidate("c2", "event-2"),
            _candidate("c3", "event-3"),
        ],
        "objective": {
            "mode": "both",
            "slip_count": 2,
            "min_legs": 2,
            "max_legs": 2,
        },
    })
    assert response.status_code == 200
    result = response.json()
    assert set(result["proposals"]) == {"combine", "distribute"}
    assert result["approval_required"] is True
    assert result["automated_bet_placement"] is False


def test_market_optimizer_api_never_forces_a_slip():
    response = client.post("/slips/markets/optimize", json={
        "candidates": [_candidate("c1", "event-1")],
        "objective": {"mode": "both", "min_legs": 2, "max_legs": 3},
    })
    assert response.status_code == 200
    assert response.json()["proposals"]["combine"]["generated_count"] == 0
    assert response.json()["proposals"]["distribute"]["generated_count"] == 0


def test_market_optimizer_api_rejects_same_event_multi_market_configuration():
    response = client.post("/slips/markets/optimize", json={
        "candidates": [
            _candidate("c1", "event-1"),
            _candidate("c2", "event-2"),
        ],
        "objective": {"mode": "combine", "max_selections_per_event": 2},
    })
    assert response.status_code == 422
