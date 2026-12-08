def _clean_name(name):
    if not isinstance(name, str):
        return None
    cleaned = " ".join(name.strip().lower().split())
    return cleaned or None


def analyze_venue_form(matches, team):
    team_key = _clean_name(team)
    home_matches = []
    away_matches = []

    for match in matches:
        if match.get("status") != "completed":
            continue

        if _clean_name(match.get("home_team")) == team_key:
            home_matches.append(match)
        elif _clean_name(match.get("away_team")) == team_key:
            away_matches.append(match)

    def calculate(records, is_home):
        wins = draws = losses = 0
        goals_scored = goals_conceded = 0

        for match in records:
            if is_home:
                scored = match.get("home_goals")
                conceded = match.get("away_goals")
            else:
                scored = match.get("away_goals")
                conceded = match.get("home_goals")

            if (
                isinstance(scored, bool)
                or not isinstance(scored, int)
                or scored < 0
                or isinstance(conceded, bool)
                or not isinstance(conceded, int)
                or conceded < 0
            ):
                continue

            goals_scored += scored
            goals_conceded += conceded

            if scored > conceded:
                wins += 1
            elif scored == conceded:
                draws += 1
            else:
                losses += 1

        total = wins + draws + losses

        return {
            "matches": total,
            "wins": wins,
            "draws": draws,
            "losses": losses,
            "goals_scored": goals_scored,
            "goals_conceded": goals_conceded,
            "points": wins * 3 + draws,
            "average_goals_scored": round(
                goals_scored / total, 2
            ) if total else 0
        }

    home = calculate(home_matches, True)
    away = calculate(away_matches, False)
    home_count = home["matches"]
    away_count = away["matches"]

    if home_count == 0 or away_count == 0:
        return {
            "team": team,
            "home": home,
            "away": away,
            "home_matches": home_count,
            "away_matches": away_count,
            "venue_form": None,
            "status": "insufficient_data"
        }

    return {
        "team": team,
        "home": home,
        "away": away,
        "home_matches": home_count,
        "away_matches": away_count,
        "home_wins": home["wins"],
        "home_draws": home["draws"],
        "home_losses": home["losses"],
        "away_wins": away["wins"],
        "away_draws": away["draws"],
        "away_losses": away["losses"],
        "home_goals_scored": home["goals_scored"],
        "home_goals_conceded": home["goals_conceded"],
        "home_points": home["points"],
        "home_average_goals": home["average_goals_scored"],
        "away_goals_scored": away["goals_scored"],
        "away_goals_conceded": away["goals_conceded"],
        "away_points": away["points"],
        "away_average_goals": away["average_goals_scored"],
        "status": "available"
    }
