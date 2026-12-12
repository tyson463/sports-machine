import math

# How much each piece of evidence matters. These are starting guesses.
# They should be tuned against real past results (backtesting).
WEIGHTS = {
    "form": 0.096,
    "venue": 0.032,
    "opponents": 1.981,
    "rest": 0.3,
    "squad": 1.0,
    "strength": 0.932,
}

HOME_ADVANTAGE = 0.127
DRAW_BASE = 0.286
SHARPNESS = 3.0


def _points_rating(wins, draws, played):
    """Wins/draws record as a fair 0 to 1 rating."""
    if not played:
        return None
    return (3 * (wins or 0) + (draws or 0)) / (3 * played)


def _goal_rating(scored, conceded, played):
    """Goal difference per match as a fair 0 to 1 rating."""
    if not played or scored is None or conceded is None:
        return None
    diff = (scored - conceded) / played
    return 1 / (1 + math.exp(-diff))


def _form_rating(team_form):
    if not isinstance(team_form, dict):
        return None
    return _points_rating(
        team_form.get("wins"),
        team_form.get("draws"),
        team_form.get("matches"),
    )


def _venue_rating(venue, side):
    """side is 'home' or 'away'."""
    if not isinstance(venue, dict):
        return None
    record = venue.get(side)
    if not isinstance(record, dict):
        return None
    points = _points_rating(
        record.get("wins"),
        record.get("draws"),
        record.get("matches"),
    )
    goals = _goal_rating(
        record.get("goals_scored"),
        record.get("goals_conceded"),
        record.get("matches"),
    )
    if points is None or goals is None:
        return points
    return 0.7 * points + 0.3 * goals


def _difference(a, b):
    """a minus b, or None if either is missing."""
    if a is None or b is None:
        return None
    return a - b


def _opponent_difference(home_opp, away_opp):
    """
    Relative gap in the quality of opponents faced.
    A team that faced tougher opponents gets credit.
    """
    home_avg = (home_opp or {}).get("average_opponent_rating")
    away_avg = (away_opp or {}).get("average_opponent_rating")

    if home_avg is None or away_avg is None:
        return None

    middle = (home_avg + away_avg) / 2
    if middle == 0:
        return 0.0

    gap = (home_avg - away_avg) / abs(middle)
    return max(-1.0, min(1.0, gap))


def _rest_difference(home_cong, away_cong):
    if not isinstance(home_cong, dict) or not isinstance(away_cong, dict):
        return None
    home_short = home_cong.get("short_rest")
    away_short = away_cong.get("short_rest")
    if not isinstance(home_short, bool) or not isinstance(away_short, bool):
        return None
    return (1 if away_short else 0) - (1 if home_short else 0)


def _squad_difference(squad_comparison):
    if not isinstance(squad_comparison, dict):
        return None
    home_score = (squad_comparison.get("home") or {}).get("availability_score")
    away_score = (squad_comparison.get("away") or {}).get("availability_score")
    if home_score is None or away_score is None:
        return None
    return (home_score - away_score) / 100


def _strength_difference(ratings):
    """
    Gap in team strength ratings (Elo style).
    A 400 point gap counts as 1.0 and is capped at 1.5.
    """
    if not isinstance(ratings, dict):
        return None
    home_rating = ratings.get("home_rating")
    away_rating = ratings.get("away_rating")
    if home_rating is None or away_rating is None:
        return None
    return max(-1.5, min(1.5, (home_rating - away_rating) / 400))


def predict_match(
    report,
    weights=None,
    home_advantage=None,
    draw_base=None,
    sharpness=None
):
    """
    Turn the report from match_engine.analyze_match into
    probabilities, a pick and a confidence level.
    """

    if not isinstance(report, dict):
        raise ValueError("Report must be an object")

    active_weights = {**WEIGHTS, **(weights or {})}
    advantage = HOME_ADVANTAGE if home_advantage is None else home_advantage
    base_draw = DRAW_BASE if draw_base is None else draw_base
    steepness = SHARPNESS if sharpness is None else sharpness

    components = {
        "form": _difference(
            _form_rating(report.get("home_form")),
            _form_rating(report.get("away_form")),
        ),
        "venue": _difference(
            _venue_rating(report.get("home_venue"), "home"),
            _venue_rating(report.get("away_venue"), "away"),
        ),
        "opponents": _opponent_difference(
            report.get("home_opponents"),
            report.get("away_opponents"),
        ),
        "rest": _rest_difference(
            report.get("home_congestion"),
            report.get("away_congestion"),
        ),
        "squad": _squad_difference(report.get("squad_comparison")),
        "strength": _strength_difference(report.get("ratings")),
    }

    used = {k: v for k, v in components.items() if v is not None}
    missing = [k for k, v in components.items() if v is None]

    diff = advantage + sum(active_weights[k] * v for k, v in used.items())

    home_raw = 1 / (1 + math.exp(-steepness * diff))
    draw = base_draw * math.exp(-abs(diff))
    remaining = 1 - draw

    probabilities = {
        "home": round(remaining * home_raw, 3),
        "draw": round(draw, 3),
        "away": round(remaining * (1 - home_raw), 3),
    }

    pick = max(probabilities, key=probabilities.get)
    top = probabilities[pick]
    coverage = len(used) / len(components)

    if top >= 0.55 and coverage >= 0.8:
        confidence = "high"
    elif top >= 0.45 and coverage >= 0.6:
        confidence = "medium"
    else:
        confidence = "low"

    reasons = []
    for name, value in sorted(
        used.items(), key=lambda item: abs(item[1]), reverse=True
    ):
        if value > 0:
            reasons.append(f"{name} favours the home team")
        elif value < 0:
            reasons.append(f"{name} favours the away team")

    from win_mode import evaluate_win_mode
    win_mode_result = evaluate_win_mode(pick, confidence)
    return {
        "fixture": report.get("fixture"),
        "win_mode": win_mode_result,
        "probabilities": probabilities,
        "pick": pick,
        "confidence": confidence,
        "data_coverage": round(coverage, 2),
        "missing_data": missing,
        "evidence": {
            "components": components,
            "weights_used": {key: active_weights[key] for key in used},
            "available_component_count": len(used),
            "total_component_count": len(components),
            "coverage": round(coverage, 2),
        },
        "model_status": "experimental_unvalidated_weights",
        "reasons": reasons,
    }
    
