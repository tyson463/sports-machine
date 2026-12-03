
def calculate_form_score(form: str) -> int:
    points = {
        "W": 3,
        "D": 1,
        "L": 0
    }

    form = form.upper()

    if not form or any(result not in points for result in form):
        raise ValueError("Form must contain only W, D, and L")

    return sum(points[result] for result in form)


def analyze_match(match: dict) -> dict:
    home_form_score = calculate_form_score(match["home_form"])
    away_form_score = calculate_form_score(match["away_form"])

    home_goals = float(match["home_goals_avg"])
    away_goals = float(match["away_goals_avg"])

    return {
        "home_team": match["home_team"],
        "away_team": match["away_team"],
        "form_analysis": {
            "home_form_score": home_form_score,
            "away_form_score": away_form_score,
            "form_difference": home_form_score - away_form_score
        },
        "goals_analysis": {
            "home_goals_average": home_goals,
            "away_goals_average": away_goals,
            "combined_goals_average": round(home_goals + away_goals, 2)
        },
        "status": "analysis_complete"
    }
  
