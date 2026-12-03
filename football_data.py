
from datetime import datetime, timezone


def normalize_team_name(name):
    """Standardize team names for consistent data matching."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Team name cannot be empty")

    return " ".join(name.strip().lower().split())


def validate_fixture(fixture):
    """Check whether a fixture contains the required information."""
    required_fields = [
        "home_team",
        "away_team",
        "kickoff",
        "competition"
    ]

    for field in required_fields:
        if not fixture.get(field):
            return False

    if normalize_team_name(fixture["home_team"]) == normalize_team_name(
        fixture["away_team"]
    ):
        return False

    return True


def create_fixture(home_team, away_team, kickoff, competition):
    """Create a standardized football fixture."""

    fixture = {
        "home_team": home_team.strip(),
        "away_team": away_team.strip(),
        "kickoff": kickoff,
        "competition": competition.strip()
    }

    if not validate_fixture(fixture):
        raise ValueError("Invalid football fixture")

    return fixture
  
