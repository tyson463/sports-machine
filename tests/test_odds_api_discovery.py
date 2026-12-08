import httpx
import pytest
from fastapi.testclient import TestClient

from main import app
from the_odds_api import ProviderRequestError, TheOddsApi

client = TestClient(app)


def test_provider_sport_discovery_normalizes_keys_without_claiming_mapping():
    payload = [
        {"key": "soccer_epl", "title": "EPL", "group": "Soccer",
         "active": True, "has_outrights": False},
        {"key": "basketball_nba", "title": "NBA", "group": "Basketball",
         "active": True, "has_outrights": False},
    ]

    client_http = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json=payload)
    ))
    try:
        result = TheOddsApi(api_key="test-secret", client=client_http).list_sports()
    finally:
        client_http.close()

    assert [item["provider_sport_key"] for item in result] == [
        "soccer_epl", "basketball_nba"
    ]
    assert all(item["mapping_status"] == "unmapped" for item in result)


def test_provider_sport_discovery_can_request_inactive_catalogue():
    seen = {}

    def handler(request):
        seen["all"] = request.url.params.get("all")
        return httpx.Response(200, json=[])

    http = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        assert TheOddsApi(api_key="test-secret", client=http).list_sports(
            all_sports=True
        ) == []
    finally:
        http.close()
    assert seen["all"] == "true"


def test_provider_sport_discovery_rejects_malformed_response():
    http = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json=[{"key": "missing-fields"}])
    ))
    try:
        with pytest.raises(ProviderRequestError, match="malformed"):
            TheOddsApi(api_key="test-secret", client=http).list_sports()
    finally:
        http.close()


def test_provider_discovery_api_reports_missing_credentials(monkeypatch):
    monkeypatch.delenv("THE_ODDS_API_KEY", raising=False)
    response = client.get("/sports/providers/the-odds-api/sports")
    assert response.status_code == 503
    assert "not configured" in response.json()["detail"]
