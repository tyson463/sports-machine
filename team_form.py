def _clean_name(name):
    """Standardize a team name so 'Arsenal ' and 'arsenal' match."""
    if not isinstance(name, str):
        return None
    cleaned = " ".join(name.strip().lower().split())
    return cleaned or None


def analyze_team_form(matches, team, limit=None):
    """
    Analyze a team's recent completed matches.
    Matches must be in chronological order.

    limit: if given, only the team's most recent `limit`
    completed matches are analyzed (for example 5).
    """

    team_key = _clean_name(team)
    results = []

    for match in matches:
        if match.get("status") != "completed":
            continue

        home_key = _clean_name(match.get("home_team"))
        away_key = _clean_name(match.get("away_team"))

        if team_key not in (home_key, away_key):
            continue

        if home_key == team_key:
            scored = match["home_goals"]
            conceded = match["away_goals"]
        else:
            scored = match["away_goals"]
            conceded = match["home_goals"]

        if scored > conceded:
            outcome = "W"
            points = 3
        elif scored == conceded:
            outcome = "D"
            points = 1
        else:
            outcome = "L"
            points = 0

        results.append({
            "outcome": outcome,
            "goals_scored": scored,
            "goals_conceded": conceded,
            "points": points
        })

    if limit is not None and limit > 0:
        results = results[-limit:]

    total = len(results)

    if total == 0:
        return {
            "team": team,
            "matches": 0,
            "wins": 0,
            "draws": 0,
            "losses": 0,
            "points": 0,
            "goals_scored": 0,
            "goals_conceded": 0,
            "goal_difference": 0,
            "average_goals_scored": 0,
            "average_goals_conceded": 0
        }

    wins = sum(r["outcome"] == "W" for r in results)
    draws = sum(r["outcome"] == "D" for r in results)
    losses = sum(r["outcome"] == "L" for r in results)

    goals_for = sum(r["goals_scored"] for r in results)
    goals_against = sum(r["goals_conceded"] for r in results)

    return {
        "team": team,
        "matches": total,
        "wins": wins,
        "draws": draws,
        "losses": losses,
        "points": sum(r["points"] for r in results),
        "goals_scored": goals_for,
        "goals_conceded": goals_against,
        "goal_difference": goals_for - goals_against,
        "average_goals_scored": round(goals_for / total, 2),
        "average_goals_conceded": round(goals_against / total, 2)
    }
    
