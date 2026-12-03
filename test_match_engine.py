from match_engine import analyze_match


def test_match_engine_combines_intelligence():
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
        }
    ]

    home_players = [
        {
            "name": "Player A",
            "status": "available",
            "importance": 5
        }
    ]

    away_players = [
        {
            "name": "Player B",
            "status": "injured",
            "importance": 5
        }
    ]

    result = analyze_match(
        matches=matches,
        home_team="Arsenal",
        away_team="Chelsea",
        kickoff="2026-12-05T15:00:00Z",
        team_ratings={
            "Chelsea": 1700,
            "Liverpool": 1900
        },
        home_players=home_players,
        away_players=away_players
    )

    assert result["fixture"]["home_team"] == "Arsenal"
    assert result["fixture"]["away_team"] == "Chelsea"

    assert result["home_form"]["matches"] == 2
    assert result["home_form"]["wins"] == 1
    assert result["home_form"]["draws"] == 1

    assert result["home_venue"]["home"]["wins"] == 1
    assert result["away_venue"]["away"]["losses"] == 0

    assert result["home_opponents"]["opponents_analyzed"] == 2
    assert result["away_opponents"]["opponents_analyzed"] == 0

    assert result["home_congestion"]["matches_previous_7_days"] == 2

    assert result["squad_comparison"]["home"]["availability_score"] == 100
    assert result["squad_comparison"]["away"]["availability_score"] == 0
