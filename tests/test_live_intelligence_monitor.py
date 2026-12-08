from datetime import datetime, timezone, timedelta

import pytest

from live_intelligence_monitor import (
    assess_live_intelligence,
    normalize_live_event,
)


NOW = datetime(2026, 12, 8, 18, 0, tzinfo=timezone.utc)


def event(**overrides):
    value = {
        "fixture_key": "2026-12-08|Team A|Team B",
        "category": "lineup",
        "summary": "Starting lineup published",
        "source": "club_site",
        "observed_at": "2026-12-08T17:30:00Z",
        "status": "verified",
        "event_id": "lineup-1",
    }
    value.update(overrides)
    return value


def test_fresh_traceable_lineup_is_review_alert_not_automatic_prediction_change():
    result = assess_live_intelligence(
        [event()],
        "2026-12-08|Team A|Team B",
        kickoff_at=NOW + timedelta(hours=1),
        now=NOW,
    )
    assert result["classification"] == "REVIEW_REQUIRED"
    assert result["verified_count"] == 1
    assert result["alerts"][0]["level"] == "REVIEW"
    assert result["provider_connected"] is False
    assert result["monitoring_active"] is False


def test_stale_critical_event_is_flagged():
    result = assess_live_intelligence(
        [event(observed_at="2026-12-07T00:00:00Z")],
        "2026-12-08|Team A|Team B",
        now=NOW,
    )
    assert result["classification"] == "STALE_CRITICAL_DATA"
    assert result["stale_count"] == 1
    assert result["alerts"][0]["level"] == "STALE"


def test_unconfirmed_event_never_becomes_verified():
    result = normalize_live_event(event(status="unconfirmed"), now=NOW)
    assert result["status"] == "unconfirmed"


def test_future_observation_is_rejected():
    with pytest.raises(ValueError, match="future"):
        normalize_live_event(
            event(observed_at="2026-12-08T19:00:00Z"), now=NOW
        )


def test_naive_timestamp_is_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        normalize_live_event(event(observed_at="2026-12-08T17:30:00"), now=NOW)


def test_events_for_other_fixtures_are_ignored():
    result = assess_live_intelligence(
        [event(fixture_key="other-match")],
        "2026-12-08|Team A|Team B",
        now=NOW,
    )
    assert result["classification"] == "NO_LIVE_DATA"
    assert result["event_count"] == 0


def test_duplicate_event_ids_are_deduplicated():
    result = assess_live_intelligence(
        [event(), event(summary="duplicate payload")],
        "2026-12-08|Team A|Team B",
        now=NOW,
    )
    assert result["event_count"] == 1


def test_no_data_is_explicit_not_a_clean_bill_of_health():
    result = assess_live_intelligence([], "match", now=NOW)
    assert result["classification"] == "NO_LIVE_DATA"
    assert result["alerts"][0]["level"] == "NO_DATA"


def test_invalid_event_and_negative_max_age_fail_closed():
    with pytest.raises(ValueError, match="missing required"):
        normalize_live_event({"fixture_key": "match"}, now=NOW)
    with pytest.raises(ValueError, match="negative"):
        normalize_live_event(event(max_age_hours=-1), now=NOW)
