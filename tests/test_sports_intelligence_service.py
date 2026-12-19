from datetime import datetime, timezone

from sports_intelligence_service import summarize_event_market_intelligence


NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)


def _event():
    return {
        "event_id": "fixture:market-intel-1",
        "competition_id": "eng_premier_league",
        "sport": "football",
        "start_time": "2026-12-20T15:00:00Z",
        "participant_a": "Arsenal",
        "participant_b": "Liverpool",
        "status": "scheduled",
        "provider": "test",
        "source_observed_at": "2026-12-19T11:59:00Z",
    }


def _quote(book, selection, odds, captured="2026-12-19T11:59:00Z", market="1x2", point=None):
    return {
        "event_id": "fixture:market-intel-1",
        "competition_id": "eng_premier_league",
        "sport": "football",
        "market": market,
        "selection": selection,
        "odds": odds,
        "provider": book.casefold().replace(" ", "_"),
        "bookmaker": book,
        "point": point,
        "captured_at": captured,
    }


def _three_book_quotes():
    quotes = []
    prices = {
        "Book A": {"Arsenal": 2.00, "Draw": 3.50, "Liverpool": 4.00},
        "Book B": {"Arsenal": 1.95, "Draw": 3.60, "Liverpool": 4.10},
        "Book C": {"Arsenal": 2.10, "Draw": 3.40, "Liverpool": 3.90},
    }
    for book, outcomes in prices.items():
        for selection, odds in outcomes.items():
            quotes.append(_quote(book, selection, odds))
    return quotes


def test_three_complete_books_produce_descriptive_no_vig_market_consensus():
    result = summarize_event_market_intelligence(
        _event(), _three_book_quotes(), now=NOW, max_age_minutes=15
    )
    assert result["analysis_status"] == "market_data_available"
    assert result["data_quality"]["fresh_quote_count"] == 9
    market = result["markets"][0]
    assert market["status"] == "multi_bookmaker_complete"
    assert market["bookmaker_count"] == 3
    assert market["complete_bookmaker_count"] == 3
    home = next(item for item in market["outcomes"] if item["selection"] == "Arsenal")
    assert home["best_odds"] == 2.1
    assert home["best_price_bookmaker"] == "Book C"
    assert 0 < home["market_implied_consensus_probability"] < 1
    assert result["prediction"]["status"] == "unavailable_unvalidated"
    assert "not an independent" in result["warning"]


def test_incomplete_book_snapshot_is_not_counted_as_complete():
    quotes = _three_book_quotes()
    quotes = [
        quote for quote in quotes
        if not (quote["bookmaker"] == "Book C" and quote["selection"] == "Draw")
    ]
    result = summarize_event_market_intelligence(_event(), quotes, now=NOW)
    market = result["markets"][0]
    assert market["bookmaker_count"] == 3
    assert market["complete_bookmaker_count"] == 2
    assert market["status"] == "two_bookmaker_complete"
    assert all(
        item["market_implied_consensus_probability"] is not None
        for item in market["outcomes"]
    )


def test_stale_quotes_are_excluded_and_reported():
    quotes = [
        _quote("Book A", "Arsenal", 2.0, "2026-12-19T11:40:00Z"),
        _quote("Book A", "Draw", 3.5, "2026-12-19T11:40:00Z"),
        _quote("Book A", "Liverpool", 4.0, "2026-12-19T11:40:00Z"),
    ]
    result = summarize_event_market_intelligence(_event(), quotes, now=NOW)
    assert result["analysis_status"] == "insufficient_fresh_market_data"
    assert result["data_quality"]["fresh_quote_count"] == 0
    assert result["data_quality"]["stale_quote_count"] == 3
    assert result["markets"] == []


def test_overlapping_double_chance_prices_do_not_get_false_no_vig_probabilities():
    quotes = []
    for book in ("Book A", "Book B"):
        for selection, odds in (("1X", 1.25), ("12", 1.30), ("X2", 1.75)):
            quotes.append(_quote(book, selection, odds, market="double_chance"))
    result = summarize_event_market_intelligence(_event(), quotes, now=NOW)
    market = result["markets"][0]
    assert market["complete_bookmaker_count"] == 2
    assert all(
        item["market_implied_consensus_probability"] is None
        for item in market["outcomes"]
    )
    assert "settlement is not safely normalized" in market["probability_note"]


def test_market_movement_uses_all_fresh_observations_not_only_latest_snapshot():
    quotes = []
    for book, old, new in (
        ("Book A", (2.10, 3.50, 4.00), (2.00, 3.60, 4.10)),
        ("Book B", (2.05, 3.45, 4.05), (1.98, 3.55, 4.15)),
    ):
        for selection, old_odds, new_odds in zip(
            ("Arsenal", "Draw", "Liverpool"), old, new
        ):
            quotes.append(_quote(book, selection, old_odds, "2026-12-19T11:45:00Z"))
            quotes.append(_quote(book, selection, new_odds, "2026-12-19T11:59:00Z"))
    result = summarize_event_market_intelligence(_event(), quotes, now=NOW)
    market = result["markets"][0]
    arsenal_moves = [
        item for item in market["price_movement"]
        if item["selection"] == "Arsenal"
    ]
    assert len(arsenal_moves) == 2
    assert all(item["direction"] == "SHORTENING" for item in arsenal_moves)
