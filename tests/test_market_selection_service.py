from datetime import datetime, timezone, timedelta

import pytest

from market_selection_service import build_market_candidates


NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
EVENT = {
    "event_id": "event-1",
    "competition_id": "eng_premier_league",
    "sport": "football",
    "start_time": (NOW + timedelta(hours=3)).isoformat(),
    "home_or_player_a": "Arsenal",
    "away_or_player_b": "Chelsea",
    "status": "scheduled",
}
QUOTE = {
    "event_id": "event-1",
    "competition_id": "eng_premier_league",
    "sport": "football",
    "market": "1x2",
    "selection": "Arsenal",
    "odds": 1.9,
    "provider": "test-provider",
    "bookmaker": "test-book",
    "captured_at": (NOW - timedelta(seconds=30)).isoformat(),
}


def test_quote_without_validated_model_is_excluded_not_invented():
    candidate = build_market_candidates(EVENT, [QUOTE], now=NOW)[0]
    assert candidate["eligibility_status"] == "excluded"
    assert candidate["model_probability"] is None
    assert candidate["expected_value"] is None
    assert "validated_model_probability_missing" in candidate["exclusion_reasons"]
    assert "market_model_not_validated" in candidate["exclusion_reasons"]


def test_validated_model_candidate_calculates_fair_odds_and_ev(monkeypatch):
    import market_selection_service

    monkeypatch.setattr(
        market_selection_service,
        "get_validated_market_model",
        lambda version, sport, competition, market: {
            "model_version": version,
            "sport": sport,
            "competition_id": competition,
            "market": market,
            "status": "validated",
            "validation_report_id": "validation-report-001",
            "sample_size": 500,
            "validated_at": NOW.isoformat(),
        },
    )
    estimate = {
        "market": "1x2",
        "selection": "Arsenal",
        "model_probability": 0.60,
        "model_version": "football-1x2-v1",
    }
    candidate = build_market_candidates(
        EVENT, [QUOTE], model_estimates=[estimate], now=NOW
    )[0]
    assert candidate["eligibility_status"] == "eligible"
    assert candidate["fair_odds"] == pytest.approx(1 / 0.60)
    assert candidate["expected_value"] == pytest.approx(0.60 * 1.9 - 1)


def test_stale_quote_is_excluded():
    quote = {**QUOTE, "captured_at": (NOW - timedelta(minutes=10)).isoformat()}
    candidate = build_market_candidates(EVENT, [quote], now=NOW, max_age_seconds=300)[0]
    assert candidate["eligibility_status"] == "excluded"
    assert "quote_stale" in candidate["exclusion_reasons"]


def test_quote_for_different_event_is_rejected():
    with pytest.raises(ValueError, match="event_id"):
        build_market_candidates(EVENT, [{**QUOTE, "event_id": "other"}], now=NOW)


def test_non_scheduled_or_started_event_is_excluded():
    event = {**EVENT, "status": "live"}
    candidate = build_market_candidates(event, [QUOTE], now=NOW)[0]
    assert candidate["eligibility_status"] == "excluded"
    assert "event_not_upcoming_scheduled" in candidate["exclusion_reasons"]


def test_future_quote_timestamp_is_excluded():
    quote = {**QUOTE, "captured_at": (NOW + timedelta(seconds=10)).isoformat()}
    candidate = build_market_candidates(EVENT, [quote], now=NOW)[0]
    assert "quote_timestamp_in_future" in candidate["exclusion_reasons"]


def test_invalid_probability_is_never_accepted():
    estimate = {
        "market": "1x2",
        "selection": "Arsenal",
        "model_probability": 1.2,
        "model_version": "bad-v1",
    }
    candidate = build_market_candidates(
        EVENT, [QUOTE], model_estimates=[estimate], now=NOW
    )[0]
    assert candidate["eligibility_status"] == "excluded"
    assert candidate["model_probability"] is None


def test_client_quote_cannot_promote_itself_with_forged_model_fields():
    forged_quote = {
        **QUOTE,
        "model_probability": 0.99,
        "model_version": "fake-validated-v1",
        "model_status": "validated",
    }
    candidate = build_market_candidates(EVENT, [forged_quote], now=NOW)[0]
    assert candidate["eligibility_status"] == "excluded"
    assert candidate["model_probability"] is None
    assert "market_model_not_validated" in candidate["exclusion_reasons"]


def test_duplicate_internal_model_estimates_for_same_selection_are_rejected():
    estimate = {
        "market": "1x2",
        "selection": "Arsenal",
        "model_probability": 0.6,
        "model_version": "football-1x2-v1",
    }
    with pytest.raises(ValueError, match="duplicate model estimate"):
        build_market_candidates(
            EVENT, [QUOTE], model_estimates=[estimate, estimate], now=NOW
        )


def test_model_estimate_matches_equivalent_numeric_line_points(monkeypatch):
    import market_selection_service

    monkeypatch.setattr(
        market_selection_service,
        "get_validated_market_model",
        lambda version, sport, competition, market: {
            "model_version": version,
            "sport": sport,
            "competition_id": competition,
            "market": market,
            "status": "validated",
            "validation_report_id": "totals-report",
            "sample_size": 400,
            "validated_at": NOW.isoformat(),
        },
    )
    quote = {
        **QUOTE,
        "market": "totals",
        "selection": "Over",
        "point": 2.5,
    }
    estimate = {
        "market": "totals",
        "selection": "Over",
        "point": "2.50",
        "model_probability": 0.58,
        "model_version": "football-totals-v1",
    }
    candidate = build_market_candidates(
        EVENT, [quote], model_estimates=[estimate], now=NOW
    )[0]
    assert candidate["eligibility_status"] == "eligible"
