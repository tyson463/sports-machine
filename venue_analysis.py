def analyze_venue_form(matches, team):
    home_matches = []
    away_matches = []

    for match in matches:
        if match.get("status") != "completed":
            continue

        if match["home_team"] == team:
            home_matches.append(match)
        elif match["away_team"] == team:
            away_matches.append(match)

    def calculate(records, is_home):
        wins = draws = losses = 0
        goals_scored = goals_conceded = 0

        for match in records:
            if is_home:
                scored = match["home_goals"]
                conceded = match["away_goals"]
                if scored is None or conceded is None:
                    continue
            else:
                scored = match["away_goals"]
                conceded = match["home_goals"]
                if scored is None or conceded is None:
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

    home_count = len(home_matches)
    away_count = len(away_matches)

    home = calculate(home_matches, True)
    away = calculate(away_matches, False)

    if home_count == 0 or away_count == 0:
        print("Insufficient match data")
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
