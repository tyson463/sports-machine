from team_form import analyze_team_form
from venue_analysis import analyze_venue_form
from opponent_strength import analyze_opponent_strength
from fixture_congestion import analyze_fixture_congestion
from squad_intelligence import compare_squads

# How many of a team's most recent completed games count as "form".
RECENT_GAMES = 5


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
        )
    }
    
