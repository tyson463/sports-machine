
from squad_intelligence import (
    analyze_squad_availability,
    compare_squads
)


def test_squad_availability():
    players = [
        {
            "name": "Player A",
            "status": "available",
            "importance": 5
        },
        {
            "name": "Player B",
            "status": "injured",
            "importance": 4
        },
        {
            "name": "Player C",
            "status": "suspended",
            "importance": 3
        },
        {
            "name": "Player D",
            "status": "doubtful",
            "importance": 2
        }
    ]

    result = analyze_squad_availability(players)

    assert result["total_players"] == 4
    assert result["available"] == 1
    assert result["injured"] == 1
    assert result["suspended"] == 1
    assert result["doubtful"] == 1
    assert result["availability_score"] == 35.71


def test_unknown_players_are_not_available():
    players = [
        {
            "name": "Player A",
            "status": "unknown",
            "importance": 5
        }
    ]

    result = analyze_squad_availability(players)

    assert result["unknown"] == 1
    assert result["available"] == 0
    assert result["availability_score"] == 0


def test_invalid_importance_is_ignored():
    players = [
        {
            "name": "Player A",
            "status": "available",
            "importance": 8
        },
        {
            "name": "Player B",
            "status": "injured",
            "importance": 4
        }
    ]

    result = analyze_squad_availability(players)

    assert result["total_players"] == 1
    assert result["injured"] == 1


def test_compare_two_squads():
    home = [
        {"name": "A", "status": "available", "importance": 5}
    ]

    away = [
        {"name": "B", "status": "injured", "importance": 5}
    ]

    result = compare_squads(home, away)

    assert result["home"]["availability_score"] == 100
    assert result["away"]["availability_score"] == 0
  
