from datetime import datetime, timezone

from ingest_odds import ingest


class FakeAdapter:
    def __init__(self):
        self.observed_at = datetime.now(timezone.utc).isoformat()

    def fetch_odds(self, **kwargs):
        assert kwargs["sport_key"] == "basketball_nba"
        observed_at = self.observed_at
        event = {
            "event_id": "ingest-1",
            "competition_id": "nba",
            "sport": "basketball",
            "start_time": "2026-12-09T19:00:00Z",
            "home_or_player_a": "Boston",
            "away_or_player_b": "New York",
            "status": "scheduled",
            "provider": "the_odds_api",
            "source_observed_at": observed_at,
        }
        quote = {
            "event_id": "ingest-1",
            "competition_id": "nba",
            "sport": "basketball",
            "market": "moneyline",
            "selection": "Boston",
            "odds": 1.8,
            "provider": "the_odds_api",
            "captured_at": observed_at,
        }
        return {
            "provider": "the_odds_api",
            "event_count": 1,
            "quote_count": 1,
            "events": [event],
            "quotes": [quote],
        }


def test_ingestion_persists_and_replay_is_idempotent(tmp_path):
    from sports_market_store import connect

    connection = connect(tmp_path / "ingest.sqlite3")
    try:
        kwargs = {
            "sport_key": "basketball_nba",
            "competition_id": "nba",
            "sport": "basketball",
            "regions": "us",
            "markets": ["h2h"],
        }
        adapter = FakeAdapter()
        first = ingest(adapter, connection, **kwargs)
        second = ingest(adapter, connection, **kwargs)
        assert first["status"] == "ingested"
        assert first["events_inserted"] == 1
        assert first["quotes_inserted"] == 1
        assert second["events_inserted"] == 0
        assert second["quotes_inserted"] == 0
        assert second["events_received"] == 1
    finally:
        connection.close()
