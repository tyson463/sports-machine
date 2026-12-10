from datetime import datetime, timedelta, timezone
import sportybet_sync as sync
from event_identity import canonical_event_id

def _payload(now):
    start = int((now + timedelta(hours=5)).timestamp() * 1000)
    return {"data": {"tournaments": [{"name": "Premier League", "categoryName": "England",
        "id": "sr:tournament:17", "events": [{"eventId": "sr:match:123",
        "homeTeamName": "Alpha FC", "awayTeamName": "Beta FC", "estimateStartTime": start,
        "markets": [{"id": "1", "desc": "1X2", "status": "0", "outcomes": [
            {"id": "1", "desc": "Home", "odds": "2.10", "isActive": True},
            {"id": "2", "desc": "Draw", "odds": "3.20", "isActive": True},
            {"id": "3", "desc": "Away", "odds": "3.50", "isActive": True}]}]}]}]}}

def test_normalize_sportybet_premier_league_fixture_and_quotes():
    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    result = sync.normalize_payload(_payload(now), now=now)
    assert len(result["events"]) == 1
    assert result["events"][0]["competition_id"] == "eng_premier_league"
    assert result["events"][0]["event_id"] == canonical_event_id(
        "football", "eng_premier_league", "Alpha FC", "Beta FC",
        (now + timedelta(hours=5)).isoformat(),
    )
    assert len(result["quotes"]) == 3
    assert {q["selection"] for q in result["quotes"]} == {"Alpha FC", "Draw", "Beta FC"}
    assert all(q["bookmaker"] == "SportyBet Kenya" for q in result["quotes"])

def test_unknown_tournament_is_not_guessed():
    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    payload = _payload(now)
    payload["data"]["tournaments"][0]["categoryName"] = "Unknown Country"
    result = sync.normalize_payload(payload, now=now)
    assert result["events"] == [] and result["quotes"] == []
    assert result["unmapped_events"] == 1

def test_far_future_events_are_excluded():
    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    payload = _payload(now)
    payload["data"]["tournaments"][0]["events"][0]["estimateStartTime"] = int((now + timedelta(days=5)).timestamp() * 1000)
    result = sync.normalize_payload(payload, now=now)
    assert result["events"] == [] and result["quotes"] == []
