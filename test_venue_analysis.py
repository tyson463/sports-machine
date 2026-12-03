
from venue_analysis import analyze_venue_form


def test_home_and_away_analysis():
    matches = [
        {
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "home_goals": 3,
            "away_goals": 1,
            "status": "completed"
        },
        {
            "home_team": "Liverpool",
            "away_team": "Arsenal",
            "home_goals": 2,
            "away_goals": 0,
            "status": "completed"
        },
        {
            "home_team": "Arsenal",
            "away_team": "Newcastle",
            "home_goals": 2,
            "away_goals": 2,
            "status": "completed"
        }
    ]

    result = analyze_venue_form(matches, "Arsenal")

    assert result["home"]["matches"] == 2
    assert result["home"]["wins"] == 1
    assert result["home"]["draws"] == 1
    assert result["home"]["points"] == 4

    assert result["away"]["matches"] == 1
    assert result["away"]["losses"] == 1
    assert result["away"]["points"] == 0


def test_empty_venue_records():
    result = analyze_venue_form([], "Arsenal")

    assert result["home"]["matches"] == 0
    assert result["away"]["matches"] == 0
    assert result["home"]["average_goals_scored"] == 0
    assert result["away"]["average_goals_scored"] == 0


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
            "home_goals": 0,
            "away_goals": 0,
            "status": "scheduled"
        }
    ]

    result = analyze_venue_form(matches, "Arsenal")

    assert result["home"]["matches"] == 1


      
