
from football_intelligence_service import analyze_football_fixture


def test_integrated_prediction_uses_only_past_matches():
    matches = [
        {
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "home_goals": 2,
            "away_goals": 0,
            "status": "completed",
            "kickoff": "2026-12-01T15:00:00Z"
        },
        {
            "home_team": "Liverpool",
            "away_team": "Arsenal",
            "home_goals": 1,
            "away_goals": 1,
            "status": "completed",
            "kickoff": "2026-12-02T15:00:00Z"
        },
        {
            "home_team": "Chelsea",
            "away_team": "Arsenal",
            "home_goals": 9,
            "away_goals": 0,
            "status": "completed",
            "kickoff": "2026-12-06T15:00:00Z"
        }
    ]

    result = analyze_football_fixture(
        home_team="Arsenal",
        away_team="Chelsea",
        kickoff="2026-12-05T15:00:00Z",
        matches=matches
    )

    assert result["status"] == "analysis_complete"
    assert result["historical_matches_used"] == 2
    assert result["squad_data_available"] is False

    probabilities = result["prediction"]["probabilities"]

    assert abs(sum(probabilities.values()) - 1.0) <= 0.002
    assert result["prediction"]["pick"] in ("home", "draw", "away")
    assert result["prediction"]["confidence"] in (
        "high", "medium", "low"
    )


def test_integrated_prediction_rejects_timezone_missing():
    try:
        analyze_football_fixture(
            home_team="Arsenal",
            away_team="Chelsea",
            kickoff="2026-12-05T15:00:00",
            matches=[]
        )
    except ValueError as error:
        assert "timezone" in str(error).lower()
    else:
        raise AssertionError("Expected timezone validation error")


def test_integrated_prediction_rejects_same_team():
    try:
        analyze_football_fixture(
            home_team="Arsenal",
            away_team="Arsenal",
            kickoff="2026-12-05T15:00:00Z",
            matches=[]
        )
    except ValueError as error:
        assert "different" in str(error).lower()
    else:
        raise AssertionError("Expected same-team validation error")
      
