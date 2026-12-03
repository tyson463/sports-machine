
from team_form import analyze_team_form


def test_team_form_calculations():
    matches = [
        {
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "home_goals": 2,
            "away_goals": 0,
            "status": "completed"
        },
        {
            "home_team": "Liverpool",
            "away_team": "Arsenal",
            "home_goals": 1,
            "away_goals": 1,
            "status": "completed"
        },
        {
            "home_team": "Arsenal",
            "away_team": "Newcastle",
            "home_goals": 1,
            "away_goals": 2,
            "status": "completed"
        }
    ]

    result = analyze_team_form(matches, "Arsenal")

    assert result["matches"] == 3
    assert result["wins"] == 1
    assert result["draws"] == 1
    assert result["losses"] == 1
    assert result["points"] == 4
    assert result["goals_scored"] == 4
    assert result["goals_conceded"] == 3
    assert result["goal_difference"] == 1
    assert result["average_goals_scored"] == 1.33


def test_ignores_unfinished_matches():
    matches = [
        {
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "home_goals": 2,
            "away_goals": 0,
            "status": "completed"
        },
        {
            "home_team": "Arsenal",
            "away_team": "Liverpool",
            "home_goals": 1,
            "away_goals": 0,
            "status": "scheduled"
        }
    ]

    result = analyze_team_form(matches, "Arsenal")

    assert result["matches"] == 1
    assert result["wins"] == 1


def test_handles_no_matches():
    result = analyze_team_form([], "Arsenal")

    assert result["matches"] == 0
    assert result["points"] == 0
    assert result["goal_difference"] == 0
  
