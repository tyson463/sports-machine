import httpx
import pytest

from sportmonks_football import (
    SportmonksConfigurationError,
    SportmonksFootball,
    SportmonksRequestError,
)


class MockResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            request = httpx.Request("GET", "https://api.sportmonks.com/test")
            response = httpx.Response(self.status_code, request=request)
            raise httpx.HTTPStatusError("provider error", request=request, response=response)

    def json(self):
        return self._payload


class MockClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params, timeout))
        return self.responses.pop(0)


def test_token_required():
    with pytest.raises(SportmonksConfigurationError):
        SportmonksFootball(api_token="")


def test_inspect_free_plan_leagues_returns_seasons_without_persisting():
    client = MockClient([
        MockResponse({"data": {"id": 271, "name": "Danish Superliga", "seasons": [
            {"id": 1001, "name": "2025/2026", "starting_at": "2025-07-01", "ending_at": "2026-06-30"}
        ]}}),
        MockResponse({"data": {"id": 501, "name": "Scottish Premiership", "seasons": [
            {"id": 2001, "name": "2025/2026"}
        ]}}),
    ])
    result = SportmonksFootball(api_token="test-token", client=client).inspect_free_plan_leagues()

    assert result["status"] == "discovery_succeeded"
    assert result["data_persisted"] is False
    assert result["scoring_data_created"] is False
    assert [item["league_id"] for item in result["leagues"]] == [271, 501]
    assert result["leagues"][0]["seasons"][0]["season_id"] == 1001
    assert all(call[1]["api_token"] == "test-token" for call in client.calls)


def test_provider_error_does_not_leak_token():
    client = MockClient([MockResponse({"message": "forbidden"}, status_code=403)])
    adapter = SportmonksFootball(api_token="private-token", client=client)

    with pytest.raises(SportmonksRequestError) as error:
        adapter.inspect_free_plan_leagues()

    assert "private-token" not in str(error.value)
    assert "HTTP 403" in str(error.value)


def test_malformed_response_is_rejected():
    client = MockClient([MockResponse({"unexpected": []})])
    adapter = SportmonksFootball(api_token="test-token", client=client)

    with pytest.raises(SportmonksRequestError):
        adapter.inspect_free_plan_leagues()
