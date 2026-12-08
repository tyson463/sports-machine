from api_sports_sync import sync_mappings
from sports_market_store import connect, list_event_observations


class FakeAdapter:
    def fetch_fixtures(self, *, competition_id, league_id, season, window="next", window_count=20):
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
        }], "requests_remaining": "71"}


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


def test_api_sports_fixture_sync_continues_after_one_league_fails(tmp_path):
    from api_sports_football import ApiSportsRequestError

    class PartiallyFailingAdapter:
        def fetch_fixtures(self, *, competition_id, league_id, season, window="next", window_count=20):
            if competition_id == "eng_premier_league":
                raise ApiSportsRequestError("API-Sports returned fixture errors: quota")
            return {"events": [{
                "event_id": "apisports-la-liga-1",
                "competition_id": competition_id,
                "sport": "football",
                "start_time": "2026-12-10T19:00:00+00:00",
                "home_or_player_a": "Barcelona",
                "away_or_player_b": "Real Madrid",
                "status": "scheduled",
                "provider": "api_sports_football",
                "source_observed_at": "2026-12-08T19:00:00+00:00",
            }]}

    connection = connect(tmp_path / "api-sports-partial.sqlite3")
    try:
        result = sync_mappings(PartiallyFailingAdapter(), connection, [
            {"competition_id": "eng_premier_league", "league_id": 39, "season": 2026},
            {"competition_id": "esp_la_liga", "league_id": 140, "season": 2026},
        ])
        assert [row["status"] for row in result] == ["provider_error", "events_ingested"]
        assert result[1]["events_inserted"] == 1
        assert len(list_event_observations(connection, "apisports-la-liga-1")) == 1
    finally:
        connection.close()



def test_discovery_failure_does_not_block_explicit_fixture_mappings(tmp_path, monkeypatch):
    import json
    import api_sports_sync
    from api_sports_football import ApiSportsRequestError

    class AdapterWithDiscoveryFailure(FakeAdapter):
        fixture_requests = 0

        def discover_current_leagues(self):
            raise ApiSportsRequestError("API-Sports returned league errors")

        def fetch_fixtures(self, **kwargs):
            self.fixture_requests += 1
            return super().fetch_fixtures(**kwargs)

    adapter = AdapterWithDiscoveryFailure()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("API_SPORTS_KEY", "test-key")
    monkeypatch.setenv("API_SPORTS_FOOTBALL_MAPPINGS", json.dumps([{
        "competition_id": "eng_premier_league",
        "league_id": 39,
        "season": 2024,
        "window": "season",
    }]))
    monkeypatch.setattr(api_sports_sync, "ApiSportsFootball", lambda: adapter)

    assert api_sports_sync.main() == 1
    report = json.loads((tmp_path / "api_sports_sync.json").read_text())
    assert report["status"] == "completed_with_errors"
    assert report["discovery_error"] == "API-Sports returned league errors"
    assert report["events_inserted"] == 1
    assert report["requests_remaining"] == "71"
    assert adapter.fixture_requests == 1
