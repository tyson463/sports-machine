
from datetime import datetime


def normalize_team_name(name):
    """Standardize team names for consistent data matching."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Team name cannot be empty")

    return " ".join(name.strip().lower().split())


def validate_kickoff(kickoff):
    """Validate ISO 8601 kickoff with timezone information."""
    if not isinstance(kickoff, str) or not kickoff.strip():
        return False

    try:
        parsed = datetime.fromisoformat(
            kickoff.strip().replace("Z", "+00:00")
        )

        return (
            parsed.tzinfo is not None
            and parsed.utcoffset() is not None
        )

    except (ValueError, TypeError):
        return False


def validate_fixture(fixture):
    """Check whether a football fixture is valid."""

    if not isinstance(fixture, dict):
        return False

    required_fields = [
        "home_team",
        "away_team",
        "kickoff",
        "competition"
    ]

    for field in required_fields:
        if field not in fixture:
            return False

    try:
        home = normalize_team_name(fixture["home_team"])
        away = normalize_team_name(fixture["away_team"])
    except ValueError:
        return False

    if home == away:
        return False

    competition = fixture["competition"]

    if not isinstance(competition, str) or not competition.strip():
        return False

    if not validate_kickoff(fixture["kickoff"]):
        return False

    return True


def create_fixture(home_team, away_team, kickoff, competition):
    """Create a standardized football fixture."""

    fixture = {
        "home_team": home_team.strip() if isinstance(home_team, str) else home_team,
        "away_team": away_team.strip() if isinstance(away_team, str) else away_team,
        "kickoff": kickoff,
        "competition": competition.strip() if isinstance(competition, str) else competition
    }

    if not validate_fixture(fixture):
        raise ValueError("Invalid football fixture")

    return fixture
    
