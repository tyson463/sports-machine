from fixture_congestion import analyze_fixture_congestion
from venue_analysis import analyze_venue_form


def test_venue_form_matches_team_names_case_and_whitespace_insensitively():
    matches = [
        {
            "status": "completed",
            "home_team": " Arsenal ",
            "away_team": "Chelsea",
            "home_goals": 2,
            "away_goals": 0,
        },
        {
            "status": "completed",
            "home_team": "Liverpool",
            "away_team": "ARSENAL",
            "home_goals": 1,
            "away_goals": 1,
        },
    ]

    result = analyze_venue_form(matches, "arsenal")

    assert result["status"] == "available"
    assert result["home_matches"] == 1
    assert result["away_matches"] == 1
    assert result["home_wins"] == 1
    assert result["away_draws"] == 1


def test_venue_form_ignores_completed_rows_with_invalid_scores():
    matches = [
        {
            "status": "completed",
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "home_goals": None,
            "away_goals": 0,
        },
        {
            "status": "completed",
            "home_team": "Liverpool",
            "away_team": "Arsenal",
            "home_goals": 1,
            "away_goals": 1,
        },
    ]

    result = analyze_venue_form(matches, "Arsenal")

    assert result["home_matches"] == 0
    assert result["away_matches"] == 1
    assert result["status"] == "insufficient_data"


def test_fixture_congestion_normalizes_team_names():
    matches = [
        {
            "status": "completed",
            "home_team": " ARSENAL ",
            "away_team": "Chelsea",
            "kickoff": "2026-12-06T15:00:00Z",
        },
    ]

    result = analyze_fixture_congestion(
        matches,
        "arsenal",
        "2026-12-08T15:00:00Z",
    )

    assert result["matches_previous_7_days"] == 1
    assert result["days_since_last_match"] == 2.0
    assert result["short_rest"] is True


def test_fixture_congestion_ignores_matches_at_or_after_target():
    matches = [
        {
            "status": "completed",
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "kickoff": "2026-12-08T15:00:00Z",
        },
        {
            "status": "completed",
            "home_team": "Arsenal",
            "away_team": "Liverpool",
            "kickoff": "2026-12-09T15:00:00Z",
        },
    ]

    result = analyze_fixture_congestion(
        matches,
        "Arsenal",
        "2026-12-08T15:00:00Z",
    )

    assert result["matches_previous_7_days"] == 0
    assert result["days_since_last_match"] is None
    assert result["short_rest"] is False
