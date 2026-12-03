def _clean_name(name):
    """Standardize a team name so 'Arsenal ' and 'arsenal' match."""
    if not isinstance(name, str):
        return None
    cleaned = " ".join(name.strip().lower().split())
    return cleaned or None


def build_elo_ratings(
    matches,
    k=20,
    home_advantage=65,
    start_rating=1500
):
    """
    Build a strength rating for every team from past results.

    Matches must be in chronological order. Every team starts at
    start_rating. Winning raises a team's rating, losing lowers it,
    and beating a strong team moves it more than beating a weak one.

    Returns a dict like {"arsenal": 1534.2, "chelsea": 1511.8}.
    """

    ratings = {}

    for match in matches:
        if match.get("status") != "completed":
            continue

        home = _clean_name(match.get("home_team"))
        away = _clean_name(match.get("away_team"))

        if home is None or away is None or home == away:
            continue

        home_goals = match.get("home_goals")
        away_goals = match.get("away_goals")

        if not isinstance(home_goals, (int, float)) or not isinstance(
            away_goals, (int, float)
        ):
            continue

        home_rating = ratings.get(home, start_rating)
        away_rating = ratings.get(away, start_rating)

        gap = (home_rating + home_advantage) - away_rating
        expected_home = 1 / (1 + 10 ** (-gap / 400))

        if home_goals > away_goals:
            actual_home = 1.0
        elif home_goals == away_goals:
            actual_home = 0.5
        else:
            actual_home = 0.0

        goal_gap = abs(home_goals - away_goals)

        if goal_gap <= 1:
            multiplier = 1.0
        elif goal_gap == 2:
            multiplier = 1.5
        else:
            multiplier = (11 + goal_gap) / 8

        change = k * multiplier * (actual_home - expected_home)

        ratings[home] = home_rating + change
        ratings[away] = away_rating - change

    return {team: round(value, 2) for team, value in ratings.items()}
      
