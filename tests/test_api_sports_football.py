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
        assert request.url.params["next"] == "20"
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



def test_discovers_current_leagues_and_seasons():
    def handler(request):
        assert request.url.path.endswith('/leagues')
        assert request.url.params['current'] == 'true'
        assert request.headers['x-apisports-key'] == 'test-key'
        return httpx.Response(200, headers={'x-ratelimit-requests-remaining': '99'}, json={
            'errors': [], 'response': [{
                'league': {'id': 39, 'name': 'Premier League', 'type': 'League'},
                'country': {'name': 'England'},
                'seasons': [
                    {'year': 2025, 'current': False},
                    {'year': 2026, 'current': True},
                ],
            }]
        })
    client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        result = ApiSportsFootball(api_key='test-key', client=client).discover_current_leagues()
        assert result['league_count'] == 1
        assert result['leagues'][0] == {
            'league_id': 39, 'name': 'Premier League', 'type': 'League',
            'country': 'England', 'current_seasons': [2026],
        }
        assert result['requests_remaining'] == '99'
    finally:
        client.close()


def test_league_discovery_rejects_provider_errors():
    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={'errors': {'plan': 'access denied'}, 'response': []})
    ))
    try:
        with pytest.raises(ApiSportsRequestError, match='league errors') as error:
            ApiSportsFootball(api_key='secret-key', client=client).discover_current_leagues()
        assert "access denied" in str(error.value)
        assert "secret-key" not in str(error.value)
    finally:
        client.close()


def test_fixture_window_is_bounded_to_protect_provider_quota():
    adapter = ApiSportsFootball(api_key="test-key")
    with pytest.raises(ValueError, match="between 1 and 20"):
        adapter.fetch_fixtures(
            competition_id="eng_premier_league", league_id=39, season=2026,
            window_count=21,
        )


def test_fetches_recent_historical_fixtures_with_last_window():
    def handler(request):
        assert request.url.params["league"] == "39"
        assert request.url.params["season"] == "2024"
        assert request.url.params["last"] == "20"
        return httpx.Response(200, json={"errors": [], "response": []})
    client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        result = ApiSportsFootball(api_key="test-key", client=client).fetch_fixtures(
            competition_id="eng_premier_league", league_id=39, season=2024,
            window="last", window_count=20,
        )
        assert result["event_count"] == 0
    finally:
        client.close()


def test_fetches_full_historical_season_without_restricted_last_parameter():
    def handler(request):
        assert request.url.params["league"] == "39"
        assert request.url.params["season"] == "2024"
        assert "last" not in request.url.params
        assert "next" not in request.url.params
        return httpx.Response(200, json={"errors": [], "response": []})
    client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        result = ApiSportsFootball(api_key="test-key", client=client).fetch_fixtures(
            competition_id="eng_premier_league", league_id=39, season=2024,
            window="season",
        )
        assert result["event_count"] == 0
    finally:
        client.close()
