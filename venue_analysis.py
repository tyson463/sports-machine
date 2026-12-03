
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
            else:
                scored = match["away_goals"]
                conceded = match["home_goals"]

            goals_scored += scored
            goals_conceded += conceded

            if scored > conceded:
                wins += 1
            elif scored == conceded:
                draws += 1
            else:
                losses += 1

        total = len(records)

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

    return {
        "team": team,
        "home": calculate(home_matches, True),
        "away": calculate(away_matches, False)
    }
  
