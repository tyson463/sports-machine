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
DEFAULT_ASIAN_HANDICAP_LINES = (-2.5, -1.5, -0.5, 0.5, 1.5, 2.5)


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


def _dixon_coles_tau(home_goals, away_goals, home_rate, away_rate, rho):
    """Low-score dependence correction from the Dixon-Coles model."""
    if home_goals == 0 and away_goals == 0:
        return 1.0 - home_rate * away_rate * rho
    if home_goals == 0 and away_goals == 1:
        return 1.0 + home_rate * rho
    if home_goals == 1 and away_goals == 0:
        return 1.0 + away_rate * rho
    if home_goals == 1 and away_goals == 1:
        return 1.0 - rho
    return 1.0


def build_score_probability_grid(
    home_expected_goals,
    away_expected_goals,
    *,
    max_goals=12,
    dixon_coles_rho=0.0,
):
    """Return normalized scoreline probabilities and omitted-tail diagnostics.

    The Dixon-Coles parameter must be estimated from training data. The default
    zero leaves the independent-Poisson score grid unchanged; this module does
    not fit rho.
    """
    home_rate = _validate_rate(home_expected_goals, "home_expected_goals")
    away_rate = _validate_rate(away_expected_goals, "away_expected_goals")
    if not isinstance(max_goals, int) or isinstance(max_goals, bool) or not 5 <= max_goals <= 30:
        raise ValueError("max_goals must be an integer between 5 and 30")
    if isinstance(dixon_coles_rho, bool) or not isinstance(dixon_coles_rho, (int, float)):
        raise ValueError("dixon_coles_rho must be a finite number")
    rho = float(dixon_coles_rho)
    if not math.isfinite(rho) or abs(rho) > 0.2:
        raise ValueError("dixon_coles_rho must be finite and between -0.2 and 0.2")

    home = _poisson(home_rate, max_goals)
    away = _poisson(away_rate, max_goals)
    raw_mass = sum(home) * sum(away)
    if raw_mass <= 0 or not math.isfinite(raw_mass):
        raise ValueError("score probability grid could not be normalized")

    weighted_rows = []
    corrected_mass = 0.0
    for home_goals, home_probability in enumerate(home):
        for away_goals, away_probability in enumerate(away):
            base_probability = home_probability * away_probability
            tau = _dixon_coles_tau(
                home_goals, away_goals, home_rate, away_rate, rho
            )
            if tau <= 0 or not math.isfinite(tau):
                raise ValueError("Dixon-Coles correction creates a non-positive score probability")
            weighted_probability = base_probability * tau
            corrected_mass += weighted_probability
            weighted_rows.append((home_goals, away_goals, weighted_probability))
    if corrected_mass <= 0 or not math.isfinite(corrected_mass):
        raise ValueError("corrected score probability grid could not be normalized")

    rows = [
        {
            "home_goals": home_goals,
            "away_goals": away_goals,
            "probability": probability / corrected_mass,
        }
        for home_goals, away_goals, probability in weighted_rows
    ]
    return {
        "home_expected_goals": home_rate,
        "away_expected_goals": away_rate,
        "max_goals_per_team": max_goals,
        "truncated_probability_mass": max(0.0, 1.0 - raw_mass),
        "normalization_mass": corrected_mass,
        "scorelines": rows,
        "dixon_coles_rho": rho,
        "model_status": "experimental_unvalidated",
        "probability_method": (
            "dixon_coles_low_score_adjusted_poisson"
            if rho else "independent_poisson_score_grid"
        ),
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



def _validate_handicap_lines(lines):
    if not isinstance(lines, (list, tuple)) or not lines:
        raise ValueError("asian_handicap_lines must be a non-empty list or tuple")
    normalized = []
    for line in lines:
        if isinstance(line, bool) or not isinstance(line, (int, float)):
            raise ValueError("asian_handicap_lines values must be finite numbers")
        line = float(line)
        if not math.isfinite(line) or abs(line) > 12:
            raise ValueError("asian_handicap_lines values must be between -12 and 12")
        quarter_steps = line * 4
        if abs(quarter_steps - round(quarter_steps)) > 1e-8:
            raise ValueError("Asian handicap lines must use quarter-goal increments")
        if line in normalized:
            raise ValueError("asian_handicap_lines values must be unique")
        normalized.append(line)
    return sorted(normalized)


def asian_handicap_settlement_probabilities(scorelines, home_handicap):
    """Return full/half win, push, half loss and full loss for a home handicap.

    Quarter lines split the stake evenly over the adjacent whole/half lines.
    This is settlement probability, not a calibrated prediction.
    """
    if isinstance(home_handicap, bool) or not isinstance(home_handicap, (int, float)):
        raise ValueError("home_handicap must be a finite number")
    line = float(home_handicap)
    if not math.isfinite(line) or abs(line) > 12:
        raise ValueError("home_handicap must be between -12 and 12")
    if abs(line * 4 - round(line * 4)) > 1e-8:
        raise ValueError("home_handicap must use quarter-goal increments")
    fraction = abs(line) % 1
    if abs(fraction - 0.25) < 1e-8:
        lower = math.floor(line * 2) / 2
        split_lines = (lower, lower + 0.5)
    elif abs(fraction - 0.75) < 1e-8:
        lower = math.floor(line * 2) / 2
        split_lines = (lower, lower + 0.5)
    else:
        split_lines = (line,)

    result = {key: 0.0 for key in ("full_win", "half_win", "push", "half_loss", "full_loss")}
    for score in scorelines:
        margin = score["home_goals"] - score["away_goals"]
        outcomes = []
        for split_line in split_lines:
            adjusted = margin + split_line
            outcomes.append("win" if adjusted > 0 else "loss" if adjusted < 0 else "push")
        if outcomes.count("win") == len(outcomes):
            bucket = "full_win"
        elif outcomes.count("loss") == len(outcomes):
            bucket = "full_loss"
        elif outcomes.count("push") == len(outcomes):
            bucket = "push"
        elif "win" in outcomes:
            bucket = "half_win"
        else:
            bucket = "half_loss"
        result[bucket] += score["probability"]
    return {key: round(value, 10) for key, value in result.items()}


def derive_football_market_probabilities(
    home_expected_goals,
    away_expected_goals,
    *,
    total_lines=DEFAULT_TOTAL_LINES,
    team_goal_lines=DEFAULT_TEAM_LINES,
    asian_handicap_lines=DEFAULT_ASIAN_HANDICAP_LINES,
    max_goals=12,
    dixon_coles_rho=0.0,
):
    """Derive coherent 1X2, totals, BTTS and team-total marginals from one grid.

    Integer totals retain a separate push probability. Asian handicaps use
    standard split-stake settlement for quarter-goal lines.
    """
    totals = _validate_lines(total_lines, "total_lines")
    team_lines = _validate_lines(team_goal_lines, "team_goal_lines")
    handicap_lines = _validate_handicap_lines(asian_handicap_lines)
    grid = build_score_probability_grid(
        home_expected_goals, away_expected_goals, max_goals=max_goals,
        dixon_coles_rho=dixon_coles_rho,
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

    asian_handicap_markets = {
        str(line): asian_handicap_settlement_probabilities(scores, line)
        for line in handicap_lines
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
            "asian_handicap_home": asian_handicap_markets,
        },
        "top_scorelines": top_scores,
        "warning": (
            "Experimental score-distribution estimates only. Expected-goal inputs "
            "are not fitted or calibrated here. Do not publish as validated picks."
        ),
    }
