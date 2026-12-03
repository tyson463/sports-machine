
from opponent_strength import analyze_opponent_strength


def test_opponent_strength_calculation():
    matches = [
        {
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "status": "completed"
        },
        {
            "home_team": "Liverpool",
            "away_team": "Arsenal",
            "status": "completed"
        },
        {
            "home_team": "Arsenal",
            "away_team": "Everton",
            "status": "completed"
        }
    ]

    ratings = {
        "Chelsea": 1800,
        "Liverpool": 1900,
        "Everton": 1500
    }

    result = analyze_opponent_strength(
        matches, "Arsenal", ratings
    )

    assert result["opponents_analyzed"] == 3
    assert result["average_opponent_rating"] == 1733.33
    assert result["strongest_opponent_rating"] == 1900
    assert result["weakest_opponent_rating"] == 1500


def test_ignores_missing_opponent_ratings():
    matches = [
        {
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "status": "completed"
        }
    ]

    result = analyze_opponent_strength(
        matches, "Arsenal", {}
    )

    assert result["opponents_analyzed"] == 0
    assert result["average_opponent_rating"] is None


def test_ignores_unfinished_matches():
    matches = [
        {
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "status": "scheduled"
        }
    ]

    result = analyze_opponent_strength(
        matches, "Arsenal", {"Chelsea": 1800}
    )

    assert result["opponents_analyzed"] == 0
  
