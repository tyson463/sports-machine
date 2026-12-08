from datetime import datetime

import pytest

from sports_data_quality import assess_snapshot_quality


def _snapshot(captured_at="2026-12-08T18:00:00Z"):
    return {
        "events": [{"event_id": "event-1"}],
        "quotes": [{"event_id": "event-1", "captured_at": captured_at}],
    }


def test_accepts_fresh_linked_snapshot():
    result = assess_snapshot_quality(
        _snapshot(), now=datetime.fromisoformat("2026-12-08T19:00:00+00:00")
    )
    assert result["status"] == "ACCEPT"
    assert result["flags"] == []


def test_reviews_stale_quotes_and_empty_quote_set():
    stale = assess_snapshot_quality(
        _snapshot("2026-12-08T10:00:00Z"),
        now=datetime.fromisoformat("2026-12-08T19:00:00+00:00"),
    )
    assert stale["status"] == "REVIEW"
    assert "STALE_QUOTES" in stale["flags"]
    empty = _snapshot()
    empty["quotes"] = []
    assert "NO_QUOTES" in assess_snapshot_quality(empty)["flags"]


def test_rejects_missing_events_duplicate_ids_and_orphan_quotes():
    empty = _snapshot()
    empty["events"] = []
    assert assess_snapshot_quality(empty)["status"] == "REJECT"
    duplicate = _snapshot()
    duplicate["events"].append({"event_id": "event-1"})
    duplicate_result = assess_snapshot_quality(
        duplicate, now=datetime.fromisoformat("2026-12-08T19:00:00+00:00")
    )
    assert "DUPLICATE_EVENT_IDS" in duplicate_result["flags"]
    orphan = _snapshot()
    orphan["quotes"][0]["event_id"] = "unknown"
    assert assess_snapshot_quality(orphan)["status"] == "REJECT"


def test_rejects_future_quotes_and_invalid_clock():
    future = assess_snapshot_quality(
        _snapshot("2026-12-08T20:00:00Z"),
        now=datetime.fromisoformat("2026-12-08T19:00:00+00:00"),
    )
    assert future["status"] == "REJECT"
    with pytest.raises(ValueError, match="timezone-aware"):
        assess_snapshot_quality(_snapshot(), now=datetime(2026, 12, 8))


def test_rejects_quote_with_competition_or_sport_mismatched_to_event():
    snapshot = _snapshot()
    snapshot["events"][0].update({
        "competition_id": "nba",
        "sport": "basketball",
    })
    snapshot["quotes"][0].update({
        "competition_id": "eng_premier_league",
        "sport": "football",
    })
    result = assess_snapshot_quality(
        snapshot, now=datetime.fromisoformat("2026-12-08T19:00:00+00:00")
    )
    assert result["status"] == "REJECT"
    assert result["flags"] == ["QUOTE_EVENT_MISMATCH"]
