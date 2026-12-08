import pytest

from market_movement import summarize_market_movement


def _quote(odds, captured_at, bookmaker="book-a", point="-3.5"):
    return {
        "event_id": "event-1",
        "provider": "the_odds_api",
        "market": "spread",
        "selection": "Team A",
        "odds": odds,
        "captured_at": captured_at,
        "bookmaker": bookmaker,
        "point": point,
    }


def test_summarizes_shortening_price_for_same_bookmaker_and_line():
    result = summarize_market_movement([
        _quote(1.95, "2026-12-08T15:00:00Z"),
        _quote(1.85, "2026-12-08T16:00:00Z"),
    ])
    assert len(result) == 1
    assert result[0]["direction"] == "SHORTENING"
    assert result[0]["first_odds"] == 1.95
    assert result[0]["last_odds"] == 1.85
    assert result[0]["raw_implied_probability_change_percentage_points"] > 0


def test_keeps_bookmakers_and_line_points_in_separate_groups():
    result = summarize_market_movement([
        _quote(1.95, "2026-12-08T15:00:00Z", "book-a", "-3.5"),
        _quote(1.85, "2026-12-08T16:00:00Z", "book-a", "-3.5"),
        _quote(1.90, "2026-12-08T15:00:00Z", "book-b", "-3.5"),
        _quote(1.80, "2026-12-08T16:00:00Z", "book-b", "-4.5"),
    ])
    assert len(result) == 3
    assert all(item["observation_count"] == 1 for item in result[1:])


def test_one_observation_is_not_reported_as_movement():
    result = summarize_market_movement([
        _quote(1.91, "2026-12-08T15:00:00Z")
    ])
    assert result[0]["direction"] == "INSUFFICIENT_DATA"
    assert result[0]["odds_change_percent"] is None


def test_rejects_invalid_odds_and_naive_timestamps():
    with pytest.raises(ValueError, match="greater than 1"):
        summarize_market_movement([_quote(1, "2026-12-08T15:00:00Z")])
    with pytest.raises(ValueError, match="timezone"):
        summarize_market_movement([_quote(1.9, "2026-12-08T15:00:00")])


def test_never_combines_quotes_from_different_providers_or_events():
    quotes = [
        _quote(1.95, "2026-12-08T15:00:00Z"),
        _quote(1.85, "2026-12-08T16:00:00Z"),
        dict(_quote(1.75, "2026-12-08T17:00:00Z"), provider="other-feed"),
        dict(_quote(1.70, "2026-12-08T18:00:00Z"), event_id="event-2"),
    ]
    result = summarize_market_movement(quotes)
    assert len(result) == 3
    assert sum(item["observation_count"] for item in result) == 4
