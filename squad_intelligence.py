
def analyze_squad_availability(players):
    """
    Analyze confirmed player availability.

    Each player should contain:
    name, team, status, p# How much of a player's importance counts as "available" for each status.
# Doubtful and unknown players are not fully missing, so they get partial
# credit. These values are starting guesses, tune them against real results.
AVAILABILITY_WEIGHTS = {
    "available": 1.0,
    "doubtful": 0.5,
    "unknown": 0.75,
    "injured": 0.0,
    "suspended": 0.0
}


def analyze_squad_availability(players):
    """
    Analyze confirmed player availability.

    Each player should contain:
    name, team, status, position and importance.

    importance is a rating from 1 to 5.
    """

    valid_statuses = set(AVAILABILITY_WEIGHTS)

    results = {
        "total_players": 0,
        "available": 0,
        "injured": 0,
        "suspended": 0,
        "doubtful": 0,
        "unknown": 0,
        "missing_importance": 0,
        "missing_players": [],
        "availability_score": None
    }

    total_importance = 0
    available_importance = 0

    for player in players:
        status = player.get("status")

        if status not in valid_statuses:
            continue

        importance = player.get("importance")

        if (
            not isinstance(importance, (int, float))
            or isinstance(importance, bool)
            or not 1 <= importance <= 5
        ):
            continue

        results["total_players"] += 1
        results[status] += 1

        total_importance += importance
        available_importance += importance * AVAILABILITY_WEIGHTS[status]

        if status != "available":
            results["missing_players"].append({
                "name": player.get("name", "Unknown"),
                "status": status,
                "importance": importance
            })

        if status == "unknown":
            results["missing_importance"] += importance

    if total_importance > 0:
        results["availability_score"] = round(
            available_importance / total_importance * 100,
            2
        )

    return results


def compare_squads(home_players, away_players):
    """Compare the availability of two squads."""

    return {
        "home": analyze_squad_availability(home_players),
        "away": analyze_squad_availability(away_players)
    }
    
