from datetime import datetime, timezone

from ingest_odds import ingest


class FakeAdapter:
    def __init__(self, snapshot):
        self.snapshot = snapshot

    def fetch_odds(self, **kwargs):
        return self.snapshot


def _snapshot():
    now = datetime.now(timezone.utc).isoformat()
    return {
        "provider": "test",
        "event_count": 1,
        "quote_count": 1,
        "events": [{
            "event_id": "ingest-1", "competition_id": "nba", "sport": "basketball",
            "start_time": "2026-12-09T19:00:00Z", "home_or_player_a": "Boston",
            "away_or_player_b": "New York", "status": "scheduled", "provider": "test",
            "source_observed_at": now,
        }],
        "quotes": [{
            "event_id": "ingest-1", "competition_id": "nba", "sport": "basketball",
            "market": "moneyline", "selection": "Boston", "odds": 1.8,
            "provider": "test", "captured_at": now,
        }],
    }


def test_quality_rejection_prevents_persistence(tmp_path):
    from sports_market_store import connect, list_event_observations

    connection = connect(tmp_path / "reject.sqlite3")
    try:
        snapshot = _snapshot()
        snapshot["events"] = []
        result = ingest(
            FakeAdapter(snapshot), connection, sport_key="basketball_nba",
            competition_id="nba", sport="basketball", regions="us", markets=["h2h"],
        )
        assert result["status"] == "rejected"
        assert list_event_observations(connection, "ingest-1") == []
    finally:
        connection.close()
