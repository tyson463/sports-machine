
import pytest

from football_data import (
    normalize_team_name,
    validate_fixture,
    validate_kickoff,
    create_fixture
)


def test_normalize_team_name():
    assert normalize_team_name("  REAL   MADRID  ") == "real madrid"


def test_reject_empty_team_name():
    with pytest.raises(ValueError):
        normalize_team_name("")


def test_reject_non_string_team_name():
    with pytest.raises(ValueError):
        normalize_team_name(None)


def test_create_valid_fixture():
    fixture = create_fixture(
        "Barcelona",
        "Real Madrid",
        "2026-12-10T20:00:00Z",
        "La Liga"
    )

    assert fixture["home_team"] == "Barcelona"
    assert fixture["away_team"] == "Real Madrid"
    assert validate_fixture(fixture) is True


def test_reject_same_team():
    fixture = {
        "home_team": "Arsenal",
        "away_team": "arsenal",
        "kickoff": "2026-12-10T20:00:00Z",
        "competition": "Premier League"
    }

    assert validate_fixture(fixture) is False


def test_reject_missing_competition():
    fixture = {
        "home_team": "Arsenal",
        "away_team": "Chelsea",
        "kickoff": "2026-12-10T20:00:00Z",
        "competition": ""
    }

    assert validate_fixture(fixture) is False


def test_reject_missing_fixture_field():
    fixture = {
        "home_team": "Arsenal",
        "away_team": "Chelsea",
        "kickoff": "2026-12-10T20:00:00Z"
    }

    assert validate_fixture(fixture) is False


def test_accept_timezone_aware_kickoff():
    assert validate_kickoff("2026-12-10T20:00:00Z") is True


def test_reject_kickoff_without_timezone():
    assert validate_kickoff("2026-12-10T20:00:00") is False


def test_reject_invalid_kickoff():
    assert validate_kickoff("not-a-date") is False


def test_reject_non_object_fixture():
    assert validate_fixture(None) is False


def test_create_fixture_rejects_invalid_data():
    with pytest.raises(ValueError):
        create_fixture(
            "Arsenal",
            "Arsenal",
            "2026-12-10T20:00:00Z",
            "Premier League"
        )
        
  
