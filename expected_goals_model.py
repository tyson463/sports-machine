"""Leakage-aware baseline expected-goals estimator for football.

This is a transparent, venue-adjusted Poisson baseline. It is not trained on
future fixtures, does not use live squad news, and remains experimental until
walk-forward validation demonstrates calibration and value.
"""
from datetime import date, datetime, timezone
from math import isfinite


def _date_value(value):
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime.combine(value, datetime.min.time())
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is not None:
        return parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _team(value):
    return value.strip().casefold() if isinstance(value, str) else ""


def _rate(total, games, prior_mean, prior_matches):
    return (total + prior_matches * prior_mean) / (games + prior_matches)


def estimate_expected_goals(
    historical_matches,
    home_team,
    away_team,
    kickoff,
    *,
    min_venue_matches=3,
    prior_matches=8.0,
):
    """Estimate home/away goal rates using only completed matches before kickoff.

    Each history row must contain date, home_team, away_team, home_goals and
    away_goals. Venue attack and defence rates are shrunk toward league venue
    averages to reduce small-sample extremes.
    """
    home_key, away_key = _team(home_team), _team(away_team)
    cutoff = _date_value(kickoff)
    if not home_key or not away_key or home_key == away_key:
        raise ValueError("Two distinct, non-empty team names are required")
    if cutoff is None:
        raise ValueError("kickoff must be a valid date or ISO datetime")
    if not isinstance(min_venue_matches, int) or isinstance(min_venue_matches, bool) or min_venue_matches < 1:
        raise ValueError("min_venue_matches must be a positive integer")
    if isinstance(prior_matches, bool) or not isinstance(prior_matches, (int, float)) or not isfinite(prior_matches) or prior_matches <= 0:
        raise ValueError("prior_matches must be a finite positive number")

    eligible = []
    for row in historical_matches:
        if not isinstance(row, dict):
            continue
        played = _date_value(row.get("date"))
        if played is None or played >= cutoff:
            continue
        try:
            hg, ag = int(row["home_goals"]), int(row["away_goals"])
        except (KeyError, TypeError, ValueError):
            continue
        h, a = _team(row.get("home_team")), _team(row.get("away_team"))
        if not h or not a or h == a or hg < 0 or ag < 0:
            continue
        eligible.append((h, a, hg, ag))

    if not eligible:
        return {"status": "insufficient_data", "reason": "No valid pre-kickoff history"}

    league_home = sum(row[2] for row in eligible) / len(eligible)
    league_away = sum(row[3] for row in eligible) / len(eligible)
    if league_home <= 0 or league_away <= 0:
        return {"status": "insufficient_data", "reason": "League venue scoring baseline is zero"}

    home_home = [r for r in eligible if r[0] == home_key]
    away_away = [r for r in eligible if r[1] == away_key]
    if len(home_home) < min_venue_matches or len(away_away) < min_venue_matches:
        return {
            "status": "insufficient_data",
            "reason": "Insufficient venue-specific history",
            "home_venue_matches": len(home_home),
            "away_venue_matches": len(away_away),
            "required_venue_matches": min_venue_matches,
        }

    home_attack = _rate(sum(r[2] for r in home_home), len(home_home), league_home, prior_matches) / league_home
    away_defence = _rate(sum(r[3] for r in away_away), len(away_away), league_home, prior_matches) / league_home
    away_attack = _rate(sum(r[3] for r in away_away), len(away_away), league_away, prior_matches) / league_away
    home_defence_rows = [r for r in eligible if r[1] == home_key]
    if len(home_defence_rows) < min_venue_matches:
        return {
            "status": "insufficient_data",
            "reason": "Insufficient home-team away-defence history",
            "home_defence_venue_matches": len(home_defence_rows),
            "required_venue_matches": min_venue_matches,
        }
    home_away_defence = _rate(sum(r[2] for r in home_defence_rows), len(home_defence_rows), league_away, prior_matches) / league_away
    away_home_defence_rows = [r for r in eligible if r[0] == away_key]
    if len(away_home_defence_rows) < min_venue_matches:
        return {
            "status": "insufficient_data",
            "reason": "Insufficient away-team home-defence history",
            "away_defence_venue_matches": len(away_home_defence_rows),
            "required_venue_matches": min_venue_matches,
        }
    away_home_defence = _rate(sum(r[3] for r in away_home_defence_rows), len(away_home_defence_rows), league_home, prior_matches) / league_home

    home_xg = league_home * home_attack * away_defence
    away_xg = league_away * away_attack * home_away_defence
    if not all(isfinite(x) and 0 < x <= 8 for x in (home_xg, away_xg)):
        return {"status": "insufficient_data", "reason": "Estimated scoring rate outside safe bounds"}

    return {
        "status": "experimental_unvalidated",
        "home_expected_goals": round(home_xg, 4),
        "away_expected_goals": round(away_xg, 4),
        "league_home_goals_per_match": round(league_home, 4),
        "league_away_goals_per_match": round(league_away, 4),
        "sample_size": len(eligible),
        "home_attack_matches": len(home_home),
        "away_defence_matches": len(away_away),
        "away_attack_matches": len(away_away),
        "home_defence_matches": len(home_defence_rows),
        "away_home_defence_matches": len(away_home_defence_rows),
        "prior_matches": float(prior_matches),
        "data_cutoff": cutoff.isoformat(),
        "method": "venue_attack_defence_poisson_baseline_with_league_shrinkage",
        "limitations": [
            "No squad or injury adjustment",
            "No opponent-quality adjustment beyond venue scoring rates",
            "No time decay or competition stratification",
            "Requires chronological walk-forward validation",
        ],
    }



def estimate_fixture_market_snapshot(
    historical_matches,
    home_team,
    away_team,
    kickoff,
    *,
    dixon_coles_rho=0.0,
    min_venue_matches=3,
    prior_matches=8.0,
):
    """Connect the experimental goal-rate baseline to coherent goal markets.

    This is a research snapshot only. It must not be treated as eligible for
    automated selection until walk-forward calibration and market validation.
    """
    estimate = estimate_expected_goals(
        historical_matches,
        home_team,
        away_team,
        kickoff,
        min_venue_matches=min_venue_matches,
        prior_matches=prior_matches,
    )
    if estimate.get("status") != "experimental_unvalidated":
        return {"status": "insufficient_data", "expected_goals": estimate}
    from market_probability_service import derive_football_market_probabilities

    markets = derive_football_market_probabilities(
        estimate["home_expected_goals"],
        estimate["away_expected_goals"],
        dixon_coles_rho=dixon_coles_rho,
    )
    return {
        "status": "experimental_unvalidated",
        "expected_goals": estimate,
        "markets": markets,
        "selection_eligible": False,
        "warning": "Research-only estimates; not calibrated or approved for automated slips.",
    }
