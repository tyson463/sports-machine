from telegram_slip_publisher import _format_slip

def sample_slip():
    return {
        "slip_number": 1, "leg_count": 3, "combined_odds": 2.8,
        "legs": [
            {
                "sport_name": "Football", "competition": "Premier League",
                "participant_a": f"Team {i}", "participant_b": f"Opponent {i}",
                "market": "1x2", "selection": f"Team {i}", "odds": 1.4,
                "kickoff": "2026-12-10T18:00:00Z",
                "price_checked_at": "2026-12-09T17:00:00Z",
                "bookmakers": ["Book A", "Book B", "Book C"],
            } for i in range(1, 4)
        ],
    }

def test_formats_three_legs_with_sources_and_timestamps():
    message = _format_slip(sample_slip(), "2026-12-09T17:05:00Z")
    assert message.count("vs") == 3
    assert message.count("Price checked: 2026-12-09 17:00 UTC") == 3
    assert message.count("Price sources: Book A, Book B, Book C") == 3
    assert "Combined odds: 2.8" in message

def test_rejects_non_three_leg_slip():
    import pytest
    slip = sample_slip()
    slip["leg_count"] = 2
    with pytest.raises(ValueError, match="exactly three"):
        _format_slip(slip, "2026-12-09T17:05:00Z")
