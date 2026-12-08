from api_sports_sync import sync_mappings
from sports_market_store import connect, list_event_observations


class FakeAdapter:
    def fetch_fixtures(self, *, competition_id, league_id, season):
        return {"events": [{
            "event_id": "apisports-1",
            "competition_id": competition_id,
            "sport": "football",
            "start_time": "2026-12-10T19:00:00+00:00",
            "home_or_player_a": "Arsenal",
            "away_or_player_b": "Chelsea",
            "status": "scheduled",
            "provider": "api_sports_football",
            "source_observed_at": "2026-12-08T19:00:00+00:00",
        }]}


def test_api_sports_fixture_sync_persists_observations(tmp_path):
    connection = connect(tmp_path / "api-sports.sqlite3")
    try:
        result = sync_mappings(FakeAdapter(), connection, [{
            "competition_id": "eng_premier_league",
            "league_id": 39,
            "season": 2026,
        }])
        assert result[0]["events_inserted"] == 1
        assert len(list_event_observations(connection, "apisports-1")) == 1
    finally:
        connection.close()
