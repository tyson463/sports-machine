import httpx
import pytest

from provider_sync import sync_event_mappings
from sports_market_store import connect, list_event_observations
from the_odds_api import ProviderRequestError, TheOddsApi


def test_fetch_events_uses_events_endpoint_without_odds():
    def handler(request):
        assert request.url.path.endswith("/sports/basketball_nba/events/")
        return httpx.Response(200, json=[{
            "id": "fixture-1",
            "commence_time": "2026-12-10T19:00:00Z",
            "home_team": "Boston",
            "away_team": "New York",
        }])
    client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        adapter = TheOddsApi(api_key="test-key", client=client)
        snapshot = adapter.fetch_events(
            sport_key="basketball_nba", competition_id="nba", sport="basketball"
        )
        assert snapshot["event_count"] == 1
        assert snapshot["events"][0]["event_id"] == "fixture-1"
        assert snapshot["events"][0]["provider"] == "the_odds_api"
    finally:
        client.close()


def test_fetch_events_rejects_malformed_provider_payload():
    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"error": "invalid"})
    ))
    try:
        adapter = TheOddsApi(api_key="test-key", client=client)
        with pytest.raises(ProviderRequestError, match="unexpected events payload"):
            adapter.fetch_events(
                sport_key="basketball_nba", competition_id="nba", sport="basketball"
            )
    finally:
        client.close()


def test_event_sync_persists_fixtures_without_any_odds_quotes(tmp_path):
    class FakeAdapter:
        provider_id = "the_odds_api"

        def fetch_events(self, *, sport_key, competition_id, sport):
            return {"events": [{
                "event_id": "event-only-1",
                "competition_id": competition_id,
                "sport": sport,
                "start_time": "2026-12-10T19:00:00Z",
                "home_or_player_a": "Boston",
                "away_or_player_b": "New York",
                "status": "scheduled",
                "provider": self.provider_id,
                "source_observed_at": "2026-12-08T19:00:00+00:00",
            }]}

    connection = connect(tmp_path / "event-only.sqlite3")
    try:
        mappings = [{
            "competition_id": "nba",
            "sport": "basketball",
            "provider_sport_key": "basketball_nba",
        }]
        discovered = [{"provider_sport_key": "basketball_nba", "active": True}]
        result = sync_event_mappings(
            FakeAdapter(), connection, mappings, discovered_sports=discovered
        )
        assert result[0]["status"] == "events_ingested"
        assert result[0]["events_inserted"] == 1
        assert len(list_event_observations(connection, "event-only-1")) == 1
    finally:
        connection.close()


def test_event_sync_rejects_unmapped_provider_key(tmp_path):
    class FakeAdapter:
        provider_id = "the_odds_api"

    connection = connect(tmp_path / "unmapped.sqlite3")
    try:
        with pytest.raises(ValueError, match="not active or discoverable"):
            sync_event_mappings(
                FakeAdapter(),
                connection,
                [{"competition_id": "nba", "sport": "basketball",
                  "provider_sport_key": "basketball_nba"}],
                discovered_sports=[],
            )
    finally:
        connection.close()
