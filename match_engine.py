from team_form import analyze_team_form
from venue_analysis import analyze_venue_form
from opponent_strength import analyze_opponent_strength
from fixture_congestion import analyze_fixture_congestion
from squad_intelligence import compare_squads

# How many of a team's most recent completed games count as "form".
RECENT_GAMES = 5


def _clean_name(name):
    if not isinstance(name, str):
        return None
    cleaned = " ".join(name.strip().lower().split())
    return cleaned or None


def _lookup_rating(team_ratings, team):
    """Find a team's rating, ignoring capitals and extra spaces."""
    key = _clean_name(team)

    for name, value in team_ratings.items():
        if _clean_name(name) != key:
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return value

    return None


def analyze_match(
    matches,
    home_team,
    away_team,
    kickoff,
    team_ratings,
    home_players,
    away_players
):
    """Combine football intelligence into one match report."""

    return {
        "fixture": {
            "home_team": home_team,
            "away_team": away_team,
            "kickoff": kickoff
        },
        "home_form": analyze_team_form(
            matches, home_team, limit=RECENT_GAMES
        ),
        "away_form": analyze_team_form(
            matches, away_team, limit=RECENT_GAMES
        ),
        "home_venue": analyze_venue_form(matches, home_team),
        "away_venue": analyze_venue_form(matches, away_team),
        "home_opponents": analyze_opponent_strength(
            matches, home_team, team_ratings
        ),
        "away_opponents": analyze_opponent_strength(
            matches, away_team, team_ratings
        ),
        "home_congestion": analyze_fixture_congestion(
            matches, home_team, kickoff
        ),
        "away_congestion": analyze_fixture_congestion(
            matches, away_team, kickoff
        ),
        "squad_comparison": compare_squads(
            home_players, away_players
        ),
        "ratings": {
            "home_rating": _lookup_rating(team_ratings, home_team),
            "away_rating": _lookup_rating(team_ratings, away_team)
        }
    }
    
