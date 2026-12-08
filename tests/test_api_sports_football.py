import httpx
import pytest

from api_sports_football import (
    ApiSportsConfigurationError,
    ApiSportsFootball,
    ApiSportsRequestError,
)


def test_requires_api_sports_key():
    with pytest.raises(ApiSportsConfigurationError):
        ApiSportsFootball(api_key="")


def test_fetches_and_normalizes_football_fixtures():
    def handler(request):
        assert request.headers["x-apisports-key"] == "test-key"
        assert request.url.params["league"] == "39"
        return httpx.Response(200, json={"errors": [], "response": [{
            "fixture": {
                "id": 12345, "date": "2026-12-10T19:00:00+00:00",
                "status": {"short": "NS"},
            },
            "teams": {"home": {"name": "Arsenal"}, "away": {"name": "Chelsea"}},
        }]})
    client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        result = ApiSportsFootball(api_key="test-key", client=client).fetch_fixtures(
            competition_id="eng_premier_league", league_id=39, season=2026
        )
        assert result["event_count"] == 1
        assert result["events"][0]["event_id"] == "12345"
        assert result["events"][0]["provider"] == "api_sports_football"
    finally:
        client.close()


def test_rejects_provider_errors_without_leaking_credentials():
    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"errors": {"token": "invalid"}, "response": []})
    ))
    try:
        adapter = ApiSportsFootball(api_key="secret-key", client=client)
        with pytest.raises(ApiSportsRequestError, match="fixture errors") as error:
            adapter.fetch_fixtures(
                competition_id="eng_premier_league", league_id=39, season=2026
            )
        assert "secret-key" not in str(error.value)
    finally:
        client.close()
