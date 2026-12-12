from fastapi.testclient import TestClient

import main


def test_booking_provider_readiness_route_passes_requested_sports(monkeypatch):
    observed = {}

    def fake_report(sports=None):
        observed["sports"] = sports
        return {
            "status": "read_only_report",
            "provider_count": 0,
            "requested_sports": list(sports or []),
            "external_requests_made": 0,
            "credits_consumed": 0,
            "booking_write_authorized": False,
            "providers": [],
        }

    monkeypatch.setattr(main, "provider_readiness_report", fake_report)
    response = TestClient(main.app).get(
        "/booking-providers/readiness?sport=football%2Cbasketball"
    )

    assert response.status_code == 200
    assert observed["sports"] == ["football", "basketball"]
    assert response.json()["external_requests_made"] == 0
    assert response.json()["credits_consumed"] == 0
    assert response.json()["booking_write_authorized"] is False


def test_booking_provider_readiness_route_defaults_to_all_sports(monkeypatch):
    observed = {}

    def fake_report(sports=None):
        observed["sports"] = sports
        return {"status": "read_only_report", "requested_sports": list(sports or [])}

    monkeypatch.setattr(main, "provider_readiness_report", fake_report)
    response = TestClient(main.app).get("/booking-providers/readiness")

    assert response.status_code == 200
    assert observed["sports"] == []
