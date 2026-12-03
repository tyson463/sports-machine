
def analyze_opponent_strength(matches, team, team_ratings):
    """
    Analyze the quality of opponents faced.

    team_ratings must contain externally supplied
    team ratings. Higher ratings mean stronger teams.
    """

    opponents = []

    for match in matches:
        if match.get("status") != "completed":
            continue

        if match["home_team"] == team:
            opponent = match["away_team"]
        elif match["away_team"] == team:
            opponent = match["home_team"]
        else:
            continue

        if opponent not in team_ratings:
            continue

        rating = team_ratings[opponent]

        if not isinstance(rating, (int, float)):
            continue

        opponents.append({
            "team": opponent,
            "rating": rating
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
  
