import math


def _clean_name(name):
    """Standardize a team name so 'Arsenal ' and 'arsenal' match."""
    if not isinstance(name, str):
        return None
    cleaned = " ".join(name.strip().lower().split())
    return cleaned or None


def analyze_opponent_strength(matches, team, team_ratings):
    """
    Analyze the quality of opponents faced.

    team_ratings must contain externally supplied
    team ratings. Higher ratings mean stronger teams.
    """

    team_key = _clean_name(team)

    ratings_by_name = {}
    for name, value in team_ratings.items():
        key = _clean_name(name)
        if key is None:
            continue
        if (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not math.isfinite(value)
        ):
            continue
        ratings_by_name[key] = value

    opponents = []

    for match in matches:
        if match.get("status") != "completed":
            continue

        home_key = _clean_name(match.get("home_team"))
        away_key = _clean_name(match.get("away_team"))

        if home_key == team_key:
            opponent_key = away_key
        elif away_key == team_key:
            opponent_key = home_key
        else:
            continue

        if opponent_key not in ratings_by_name:
            continue

        opponents.append({
            "team": opponent_key,
            "rating": ratings_by_name[opponent_key]
        })

    total = len(opponents)

    if total == 0:
        return {
            "team": team,
            "opponents_analyzed": 0,
            "average_opponent_rating": None,
            "strongest_opponent_rating": None,
            "weakest_opponent_rating": None
        }

    ratings = [item["rating"] for item in opponents]

    return {
        "team": team,
        "opponents_analyzed": total,
        "average_opponent_rating": round(
            sum(ratings) / total, 2
        ),
        "strongest_opponent_rating": max(ratings),
        "weakest_opponent_rating": min(ratings)
    }
    
