"""Score-distribution market probabilities for football.

This module converts supplied expected-goal rates into internally consistent
market probabilities. It does NOT estimate the expected-goal rates, fit a
calibrator, or claim predictive validation. Keep outputs in shadow mode until
the upstream rates and each market pass chronological out-of-sample validation.
"""
from __future__ import annotations

import math


DEFAULT_TOTAL_LINES = (0.5, 1.5, 2.5, 3.5, 4.5)
DEFAULT_TEAM_LINES = (0.5, 1.5, 2.5)


def _validate_rate(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite positive number")
    value = float(value)
    if not math.isfinite(value) or value <= 0 or value > 10:
        raise ValueError(f"{name} must be greater than 0 and at most 10")
    return value


def _validate_lines(lines, name):
    if not isinstance(lines, (list, tuple)) or not lines:
        raise ValueError(f"{name} must be a non-empty list or tuple")
    normalized = []
    for line in lines:
        if isinstance(line, bool) or not isinstance(line, (int, float)):
            raise ValueError(f"{name} values must be finite numbers")
        line = float(line)
        if not math.isfinite(line) or line < 0 or line > 12:
            raise ValueError(f"{name} values must be between 0 and 12")
        if line in normalized:
            raise ValueError(f"{name} values must be unique")
        normalized.append(line)
    return sorted(normalized)


def _poisson(rate, max_goals):
    probabilities = [math.exp(-rate)]
    for goals in range(1, max_goals + 1):
        probabilities.append(probabilities[-1] * rate / goals)
    return probabilities


def build_score_probability_grid(
    home_expected_goals,
    away_expected_goals,
    *,
    max_goals=12,
):
    """Return normalized scoreline probabilities and omitted-tail diagnostics."""
    home_rate = _validate_rate(home_expected_goals, "home_expected_goals")
    away_rate = _validate_rate(away_expected_goals, "away_expected_goals")
    if not isinstance(max_goals, int) or isinstance(max_goals, bool) or not 5 <= max_goals <= 30:
        raise ValueError("max_goals must be an integer between 5 and 30")

    home = _poisson(home_rate, max_goals)
    away = _poisson(away_rate, max_goals)
    raw_mass = sum(home) * sum(away)
    if raw_mass <= 0 or not math.isfinite(raw_mass):
        raise ValueError("score probability grid could not be normalized")

    rows = []
    for home_goals, home_probability in enumerate(home):
        for away_goals, away_probability in enumerate(away):
            rows.append({
                "home_goals": home_goals,
                "away_goals": away_goals,
                "probability": (home_probability * away_probability) / raw_mass,
            })
    return {
        "home_expected_goals": home_rate,
        "away_expected_goals": away_rate,
        "max_goals_per_team": max_goals,
        "truncated_probability_mass": max(0.0, 1.0 - raw_mass),
        "normalization_mass": raw_mass,
        "scorelines": rows,
        "model_status": "experimental_unvalidated",
        "probability_method": "independent_poisson_score_grid",
    }


def _over_under(scorelines, value_fn, line):
    over = under = push = 0.0
    for score in scorelines:
        value = value_fn(score)
        probability = score["probability"]
        if value > line:
            over += probability
        elif value < line:
            under += probability
        else:
            push += probability
    return {
        "over": round(over, 10),
        "under": round(under, 10),
        "push": round(push, 10),
    }


def derive_football_market_probabilities(
    home_expected_goals,
    away_expected_goals,
    *,
    total_lines=DEFAULT_TOTAL_LINES,
    team_goal_lines=DEFAULT_TEAM_LINES,
    max_goals=12,
):
    """Derive coherent 1X2, totals, BTTS and team-total marginals from one grid.

    Integer totals retain a separate push probability. Quarter-goal Asian
    settlement is deliberately not approximated by this function.
    """
    totals = _validate_lines(total_lines, "total_lines")
    team_lines = _validate_lines(team_goal_lines, "team_goal_lines")
    grid = build_score_probability_grid(
        home_expected_goals, away_expected_goals, max_goals=max_goals
    )
    scores = grid["scorelines"]

    home_win = sum(s["probability"] for s in scores if s["home_goals"] > s["away_goals"])
    draw = sum(s["probability"] for s in scores if s["home_goals"] == s["away_goals"])
    away_win = sum(s["probability"] for s in scores if s["home_goals"] < s["away_goals"])
    btts_yes = sum(
        s["probability"] for s in scores
        if s["home_goals"] > 0 and s["away_goals"] > 0
    )

    total_markets = {
        str(line): _over_under(
            scores, lambda s: s["home_goals"] + s["away_goals"], line
        )
        for line in totals
    }
    home_team_markets = {
        str(line): _over_under(scores, lambda s: s["home_goals"], line)
        for line in team_lines
    }
    away_team_markets = {
        str(line): _over_under(scores, lambda s: s["away_goals"], line)
        for line in team_lines
    }

    top_scores = sorted(
        scores, key=lambda s: (-s["probability"], s["home_goals"], s["away_goals"])
    )[:5]

    return {
        **grid,
        "markets": {
            "1x2": {
                "home": round(home_win, 10),
                "draw": round(draw, 10),
                "away": round(away_win, 10),
            },
            "double_chance": {
                "home_or_draw": round(home_win + draw, 10),
                "draw_or_away": round(draw + away_win, 10),
                "home_or_away": round(home_win + away_win, 10),
            },
            "both_teams_to_score": {
                "yes": round(btts_yes, 10),
                "no": round(1.0 - btts_yes, 10),
            },
            "match_totals": total_markets,
            "home_team_totals": home_team_markets,
            "away_team_totals": away_team_markets,
        },
        "top_scorelines": top_scores,
        "warning": (
            "Experimental score-distribution estimates only. Expected-goal inputs "
            "are not fitted or calibrated here. Do not publish as validated picks."
        ),
    }
