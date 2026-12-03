import math


def calculate_form_score(form: str) -> int:
    points = {
        "W": 3,
        "D": 1,
        "L": 0
    }

    if not isinstance(form, str):
        raise ValueError("Form must be a string")

    form = form.strip().upper()

    if not form or any(result not in points for result in form):
        raise ValueError("Form must contain only W, D, and L")

    return sum(points[result] for result in form)


def calculate_form_rating(form: str) -> float:
    """Form as a fair 0 to 1 rating, no matter how many games."""
    score = calculate_form_score(form)
    return round(score / (3 * len(form.strip())), 3)


def analyze_match(match: dict) -> dict:
    if not isinstance(match, dict):
        raise ValueError("Match data must be an object")

    required_fields = [
        "home_team",
        "away_team",
        "home_form",
        "away_form",
        "home_goals_avg",
        "away_goals_avg"
    ]

    missing = [
        field for field in required_fields
        if field not in match or match[field] is None
    ]

    if missing:
        raise ValueError(
            f"Missing required fields: {', '.join(missing)}"
        )

    home_team = str(match["home_team"]).strip()
    away_team = str(match["away_team"]).strip()

    if not home_team or not away_team:
        raise ValueError("Team names cannot be empty")

    home_form_score = calculate_form_score(match["home_form"])
    away_form_score = calculate_form_score(match["away_form"])

    home_form_rating = calculate_form_rating(match["home_form"])
    away_form_rating = calculate_form_rating(match["away_form"])

    try:
        home_goals = float(match["home_goals_avg"])
        away_goals = float(match["away_goals_avg"])
    except (TypeError, ValueError):
        raise ValueError("Goals averages must be numbers")

    if not math.isfinite(home_goals) or not math.isfinite(away_goals):
        raise ValueError("Goals averages must be finite numbers")

    if home_goals < 0 or away_goals < 0:
        raise ValueError("Goals averages cannot be negative")

    return {
        "home_team": home_team,
        "away_team": away_team,
        "form_analysis": {
            "home_form_score": home_form_score,
            "away_form_score": away_form_score,
            "form_difference": home_form_score - away_form_score,
            "home_form_rating": home_form_rating,
            "away_form_rating": away_form_rating,
            "form_rating_difference": round(
                home_form_rating - away_form_rating, 3
            )
        },
        "goals_analysis": {
            "home_goals_average": home_goals,
            "away_goals_average": away_goals,
            "combined_goals_average": round(
                home_goals + away_goals, 2
            )
        },
        "status": "analysis_complete"
  }
  
