
from fixture_congestion import analyze_fixture_congestion


def test_detects_short_rest():
    matches = [
        {
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "kickoff": "2026-12-01T18:00:00Z",
            "status": "completed"
        }
    ]

    result = analyze_fixture_congestion(
        matches,
        "Arsenal",
        "2026-12-03T18:00:00Z"
    )

    assert result["days_since_last_match"] == 2
    assert result["short_rest"] is True
    assert result["matches_previous_7_days"] == 1


def test_detects_no_short_rest():
    matches = [
        {
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "kickoff": "2026-11-25T18:00:00Z",
            "status": "completed"
        }
    ]

    result = analyze_fixture_congestion(
        matches,
        "Arsenal",
        "2026-12-03T18:00:00Z"
    )

    assert result["short_rest"] is False
    assert result["days_since_last_match"] == 8


def test_ignores_future_and_unfinished_matches():
    matches = [
        {
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "kickoff": "2026-12-05T18:00:00Z",
            "status": "scheduled"
        }
    ]

    result = analyze_fixture_congestion(
        matches,
        "Arsenal",
        "2026-12-03T18:00:00Z"
    )

    assert result["matches_previous_7_days"] == 0
    assert result["days_since_last_match"] is None


def test_rejects_timezone_missing():
    matches = []

    try:
        analyze_fixture_congestion(
            matches,
            "Arsenal",
            "2026-12-03T18:00:00"
        )
        assert False, "Expected ValueError"
    except ValueError:
        assert True
      


def test_missing_history_is_unknown_not_no_short_rest():
    result = analyze_fixture_congestion(
        [], "Arsenal", "2026-12-03T18:00:00Z"
    )

    assert result["days_since_last_match"] is None
    assert result["short_rest"] is None
