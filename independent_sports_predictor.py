"""Independent, results-driven event predictions for the multi-sport pipeline.

This model uses only completed score observations from the same competition.
It deliberately does not read bookmaker prices or market quotes. It is an
experimental Elo baseline, not a validated betting model.
"""
from collections import defaultdict
from datetime import datetime, timezone
import math

from event_identity import _team_key
from match_intelligence import build_match_intelligence

DEFAULT_RATING = 1500.0
ELO_K = 24.0
ELO_SCALE = 400.0
MIN_TEAM_MATCHES = 5
MIN_COMPETITION_RESULTS = 20


def _time(value):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamps must include a timezone")
    return parsed.astimezone(timezone.utc)


def _result_key(row):
    return (
        str(row.get("event_id") or ""),
        str(row.get("sport") or "").lower(),
        str(row.get("competition_id") or "").lower(),
    )


def _deduplicate_results(results, before):
    """Keep one unambiguous score per event; discard conflicting event scores."""
    grouped = defaultdict(list)
    for row in results:
        try:
            start = _time(row["start_time"])
            if start >= before:
                continue
            a = str(row["participant_a"]).strip()
            b = str(row["participant_b"]).strip()
            score_a = int(row["score_a"])
            score_b = int(row["score_b"])
            if not a or not b or a.casefold() == b.casefold() or min(score_a, score_b) < 0:
                continue
            grouped[_result_key(row)].append((start, a, b, score_a, score_b))
        except (KeyError, TypeError, ValueError, OverflowError):
            continue

    clean = []
    for rows in grouped.values():
        score_pairs = {(row[3], row[4]) for row in rows}
        if len(score_pairs) != 1:
            continue
        clean.append(max(rows, key=lambda row: row[0]))
    return sorted(clean, key=lambda row: row[0])


def _expected(rating_a, rating_b):
    exponent = max(-12.0, min(12.0, (rating_b - rating_a) / ELO_SCALE))
    return 1.0 / (1.0 + 10.0 ** exponent)



def _recent_form_intelligence(history, sport, team_a, team_b, *, rating_a, rating_b, window=5):
    """Describe recent results separately from Elo probabilities and betting value.

    This is an evidence layer, not a probability adjustment or eligibility gate.
    History is chronological and contains only completed events before kickoff.
    """
    keys = {"a": _team_key(team_a), "b": _team_key(team_b)}
    appearances = {"a": [], "b": []}
    for _, home, away, score_home, score_away in history:
        home_key, away_key = _team_key(home), _team_key(away)
        for side, team_key in keys.items():
            if team_key == home_key:
                scored, conceded, venue = score_home, score_away, "home"
            elif team_key == away_key:
                scored, conceded, venue = score_away, score_home, "away"
            else:
                continue
            if scored > conceded:
                points, outcome = (3 if sport == "football" else 1), "win"
            elif scored < conceded:
                points, outcome = 0, "loss"
            else:
                points, outcome = (1 if sport == "football" else None), ("draw" if sport == "football" else "tie_ignored")
            appearances[side].append({
                "outcome": outcome, "points": points,
                "score_difference": scored - conceded, "venue": venue,
            })

    summary = {}
    for side, rows in appearances.items():
        recent, previous = rows[-window:], rows[-2 * window:-window]
        valid_recent = [row for row in recent if row["points"] is not None]
        valid_previous = [row for row in previous if row["points"] is not None]
        summary[side] = {
            "matches_available": len(rows),
            "recent_matches": len(recent),
            "previous_matches": len(previous),
            "recent_points_per_match": round(sum(row["points"] for row in valid_recent) / len(valid_recent), 3) if valid_recent else None,
            "previous_points_per_match": round(sum(row["points"] for row in valid_previous) / len(valid_previous), 3) if valid_previous else None,
            "recent_score_difference_per_match": round(sum(row["score_difference"] for row in recent) / len(recent), 3) if recent else None,
            "recent_wins": sum(row["outcome"] == "win" for row in recent),
            "recent_draws": sum(row["outcome"] == "draw" for row in recent),
            "recent_losses": sum(row["outcome"] == "loss" for row in recent),
            "recent_home_matches": sum(row["venue"] == "home" for row in recent),
            "recent_away_matches": sum(row["venue"] == "away" for row in recent),
        }

    signals = []
    minimum_signal_matches = 3
    for side, own, opponent in (("a", summary["a"], summary["b"]), ("b", summary["b"], summary["a"])):
        recent_rate, opponent_rate = own["recent_points_per_match"], opponent["recent_points_per_match"]
        prior_rate = own["previous_points_per_match"]
        if (
            own["recent_matches"] >= minimum_signal_matches
            and opponent["recent_matches"] >= minimum_signal_matches
            and recent_rate is not None and opponent_rate is not None
            and recent_rate - opponent_rate >= 0.6
        ):
            signals.append({"type": "recent_form_advantage", "side": side,
                            "evidence": "Recent points per match exceed the opponent's by at least 0.6 across at least three recent matches.",
                            "strength": round(recent_rate - opponent_rate, 3),
                            "sample_matches": min(own["recent_matches"], opponent["recent_matches"])})
        if (
            own["recent_matches"] >= minimum_signal_matches
            and own["previous_matches"] >= minimum_signal_matches
            and recent_rate is not None and prior_rate is not None
            and recent_rate - prior_rate >= 0.6
        ):
            signals.append({"type": "form_improvement", "side": side,
                            "evidence": "Recent points per match improved by at least 0.6 versus the preceding window, with at least three matches in each window.",
                            "strength": round(recent_rate - prior_rate, 3),
                            "sample_matches": own["recent_matches"]})
    # Surface a possible overlooked underdog: the long-run rating trails,
    # but recent results show a meaningful advantage or improvement.
    for side, own_rating, opponent_rating in (
        ("a", rating_a, rating_b), ("b", rating_b, rating_a)
    ):
        supporting = [
            signal["type"] for signal in signals
            if signal["side"] == side
            and signal["type"] in {"recent_form_advantage", "form_improvement"}
        ]
        if own_rating < opponent_rating and supporting:
            signals.append({
                "type": "underdog_recent_form_signal",
                "side": side,
                "evidence": "Long-run rating is lower, but recent-form evidence points in this participant's favour.",
                "supporting_signals": supporting,
                "rating_gap": round(opponent_rating - own_rating, 2),
            })

    return {
        "status": "evidence_available" if any(summary[s]["recent_matches"] for s in summary) else "insufficient_recent_history",
        "window_matches": window, "teams": summary, "signals": signals,
        "use": "diagnostic_only_not_a_probability_or_betting_gate",
    }


def predict_event(event, results, *, min_team_matches=MIN_TEAM_MATCHES, prepared_history=None):
    """Predict participant A/draw/participant B from prior same-competition results."""
    if not isinstance(event, dict):
        raise ValueError("event must be an object")
    try:
        kickoff = _time(event["start_time"])
        sport = str(event["sport"]).strip().lower()
        competition = str(event["competition_id"]).strip().lower()
        event_id = str(event["event_id"]).strip()
        team_a = str(event.get("participant_a") or event.get("home_or_player_a") or "").strip()
        team_b = str(event.get("participant_b") or event.get("away_or_player_b") or "").strip()
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("event is missing valid identity or kickoff fields") from error
    team_a_key, team_b_key = _team_key(team_a), _team_key(team_b)
    if not all((event_id, sport, competition, team_a_key, team_b_key)) or team_a_key == team_b_key:
        raise ValueError("event identity and two distinct participants are required")
    if min_team_matches < 1:
        raise ValueError("min_team_matches must be positive")

    # Filter raw rows before de-duplication so no other sport or competition
    # can enter this rating pool.
    if prepared_history is None:
        scoped_results = [
            row for row in results
            if str(row.get("sport") or "").strip().lower() == sport
            and str(row.get("competition_id") or "").strip().lower() == competition
        ]
        history = _deduplicate_results(scoped_results, kickoff)
    else:
        history = prepared_history
    ratings = defaultdict(lambda: DEFAULT_RATING)
    appearances = defaultdict(int)
    draws = 0
    completed = 0
    for _, a, b, score_a, score_b in history:
        # A tied final score is a valid football draw, but not a valid
        # match-winner observation for sports whose regulation result must
        # resolve to one participant (e.g. basketball and tennis).
        if score_a == score_b and sport != "football":
            continue
        a_key, b_key = _team_key(a), _team_key(b)
        if not a_key or not b_key or a_key == b_key:
            continue
        expected_a = _expected(ratings[a_key], ratings[b_key])
        if score_a > score_b:
            actual_a = 1.0
        elif score_a < score_b:
            actual_a = 0.0
        else:
            actual_a = 0.5
            draws += 1
        ratings[a_key] += ELO_K * (actual_a - expected_a)
        ratings[b_key] += ELO_K * ((1.0 - actual_a) - (1.0 - expected_a))
        appearances[a_key] += 1
        appearances[b_key] += 1
        completed += 1

    if completed < MIN_COMPETITION_RESULTS:
        return {
            "status": "insufficient_history",
            "reason": "competition_history_below_minimum",
            "historical_events": completed,
            "required_competition_events": MIN_COMPETITION_RESULTS,
            "model_version": "independent_elo_v1",
            "probabilities": None,
        }
    if appearances[team_a_key] < min_team_matches or appearances[team_b_key] < min_team_matches:
        return {
            "status": "insufficient_history",
            "reason": "participant_history_below_minimum",
            "historical_events": completed,
            "participant_a_matches": appearances[team_a_key],
            "participant_b_matches": appearances[team_b_key],
            "required_matches_per_participant": min_team_matches,
            "model_version": "independent_elo_v1",
            "probabilities": None,
        }

    expected_a = _expected(ratings[team_a_key], ratings[team_b_key])
    draw_rate = (draws + 1.0) / (completed + 2.0)
    # Empirical draw frequency is competition-specific and based only on
    # prior results. No draw probability is fabricated for no-draw sports.
    draw_probability = draw_rate if sport == "football" else 0.0
    remaining = 1.0 - draw_probability
    probabilities = {
        "participant_a": round(remaining * expected_a, 6),
        "participant_b": round(remaining * (1.0 - expected_a), 6),
    }
    if sport == "football":
        probabilities["draw"] = round(draw_probability, 6)
    pick_key = max(probabilities, key=probabilities.get)
    return {
        "status": "prediction_available",
        "model_version": "independent_elo_v1",
        "probability_source": "historical_results_only",
        "bookmaker_odds_used": False,
        "market_quotes_used": False,
        "historical_events": completed,
        "participant_a_matches": appearances[team_a_key],
        "participant_b_matches": appearances[team_b_key],
        "rating_a": round(ratings[team_a_key], 2),
        "rating_b": round(ratings[team_b_key], 2),
        "rating_difference": round(ratings[team_a_key] - ratings[team_b_key], 2),
        "recent_form_intelligence": _recent_form_intelligence(
            history, sport, team_a, team_b,
            rating_a=ratings[team_a_key], rating_b=ratings[team_b_key],
        ),
        "match_intelligence": build_match_intelligence(history, event),
        "probabilities": probabilities,
        "predicted_outcome": {
            "participant_a": team_a,
            "draw": "Draw",
            "participant_b": team_b,
        }[pick_key],
        "predicted_outcome_key": pick_key,
        "confidence": "experimental_unvalidated",
        "warning": "Independent baseline only; not validated for betting decisions.",
    }


def predict_upcoming_events(events, results, *, min_team_matches=MIN_TEAM_MATCHES):
    predictions = []
    for event in events:
        try:
            prediction = predict_event(event, results, min_team_matches=min_team_matches)
        except (TypeError, ValueError) as error:
            prediction = {
                "status": "invalid_event",
                "reason": str(error),
                "model_version": "independent_elo_v1",
                "probabilities": None,
            }
        predictions.append({
            "event_id": event.get("event_id"),
            "sport": event.get("sport"),
            "competition_id": event.get("competition_id"),
            "start_time": event.get("start_time"),
            "participant_a": event.get("participant_a") or event.get("home_or_player_a"),
            "participant_b": event.get("participant_b") or event.get("away_or_player_b"),
            "prediction": prediction,
        })
    return predictions


def _poisson_total_probabilities(expected_total, line):
    """Return over/under/push probabilities for a Poisson total-goals estimate."""
    if isinstance(line, bool) or not isinstance(line, (int, float)):
        raise ValueError("line must be numeric")
    line = float(line)
    if not math.isfinite(line) or line < 0:
        raise ValueError("line must be a finite non-negative number")
    lam = max(0.05, min(float(expected_total), 10.0))
    limit = max(30, int(math.ceil(lam + 15 * math.sqrt(lam + 1))))
    probabilities = []
    probability = math.exp(-lam)
    probabilities.append(probability)
    for goals in range(1, limit + 1):
        probability *= lam / goals
        probabilities.append(probability)
    if abs(line - round(line)) < 1e-9:
        threshold = int(round(line))
        under = sum(probabilities[:threshold])
        push = probabilities[threshold] if threshold < len(probabilities) else 0.0
        over = max(0.0, 1.0 - under - push)
    else:
        threshold = int(math.floor(line)) + 1
        under = sum(probabilities[:threshold])
        push = 0.0
        over = max(0.0, 1.0 - under)
    total = over + under + push
    return {
        "over": over / total,
        "under": under / total,
        "push": push / total,
    }


def predict_football_total_goals(
    event, results, *, line=2.5, min_team_matches=MIN_TEAM_MATCHES,
    min_competition_results=MIN_COMPETITION_RESULTS, prepared_history=None,
):
    """Estimate football match totals from prior same-competition score history only.

    Uses venue-specific team scoring/conceding rates, shrunk toward competition
    averages, and a Poisson total-goals distribution. No odds are read.
    """
    if not isinstance(event, dict):
        raise ValueError("event must be an object")
    try:
        kickoff = _time(event["start_time"])
        sport = str(event["sport"]).strip().lower()
        competition = str(event["competition_id"]).strip().lower()
        event_id = str(event["event_id"]).strip()
        team_a = str(event.get("participant_a") or "").strip()
        team_b = str(event.get("participant_b") or "").strip()
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("event is missing valid identity or kickoff fields") from error
    if sport != "football":
        return {"status": "unsupported_sport", "reason": "football_totals_model_only", "probabilities": None}
    if not all((event_id, competition, team_a, team_b)) or team_a.casefold() == team_b.casefold():
        raise ValueError("event identity and two distinct participants are required")
    if min_team_matches < 1 or min_competition_results < 1:
        raise ValueError("history minimums must be positive")
    if prepared_history is None:
        scoped = [
            row for row in results
            if str(row.get("sport") or "").strip().lower() == sport
            and str(row.get("competition_id") or "").strip().lower() == competition
        ]
        history = _deduplicate_results(scoped, kickoff)
    else:
        history = prepared_history
    if len(history) < min_competition_results:
        return {
            "status": "insufficient_history", "reason": "competition_history_below_minimum",
            "historical_events": len(history), "probabilities": None,
        }

    appearances = defaultdict(int)
    overall_for = defaultdict(list)
    overall_against = defaultdict(list)
    home_for, home_against = defaultdict(list), defaultdict(list)
    away_for, away_against = defaultdict(list), defaultdict(list)
    league_home, league_away = [], []
    for _, home, away, goals_home, goals_away in history:
        league_home.append(goals_home)
        league_away.append(goals_away)
        appearances[home] += 1
        appearances[away] += 1
        overall_for[home].append(goals_home)
        overall_against[home].append(goals_away)
        overall_for[away].append(goals_away)
        overall_against[away].append(goals_home)
        home_for[home].append(goals_home)
        home_against[home].append(goals_away)
        away_for[away].append(goals_away)
        away_against[away].append(goals_home)

    if appearances[team_a] < min_team_matches or appearances[team_b] < min_team_matches:
        return {
            "status": "insufficient_history", "reason": "participant_history_below_minimum",
            "historical_events": len(history),
            "participant_a_matches": appearances[team_a],
            "participant_b_matches": appearances[team_b],
            "probabilities": None,
        }

    league_home_avg = max(0.05, sum(league_home) / len(league_home))
    league_away_avg = max(0.05, sum(league_away) / len(league_away))
    prior_weight = 5.0

    def shrunk(values, fallback, prior):
        if not values:
            values = fallback
        return (sum(values) + prior * prior_weight) / (len(values) + prior_weight)

    a_home_for = shrunk(home_for[team_a], overall_for[team_a], league_home_avg)
    a_home_against = shrunk(home_against[team_a], overall_against[team_a], league_away_avg)
    b_away_for = shrunk(away_for[team_b], overall_for[team_b], league_away_avg)
    b_away_against = shrunk(away_against[team_b], overall_against[team_b], league_home_avg)

    expected_a = league_home_avg * (a_home_for / league_home_avg) * (b_away_against / league_home_avg)
    expected_b = league_away_avg * (b_away_for / league_away_avg) * (a_home_against / league_away_avg)
    expected_total = max(0.1, min(10.0, expected_a + expected_b))
    probabilities = _poisson_total_probabilities(expected_total, line)
    return {
        "status": "prediction_available",
        "model_version": "football_poisson_totals_v1",
        "probability_source": "historical_results_only",
        "bookmaker_odds_used": False,
        "market_quotes_used": False,
        "historical_events": len(history),
        "participant_a_matches": appearances[team_a],
        "participant_b_matches": appearances[team_b],
        "expected_goals_a": round(expected_a, 4),
        "expected_goals_b": round(expected_b, 4),
        "expected_total_goals": round(expected_total, 4),
        "line": float(line),
        "probabilities": {key: round(value, 8) for key, value in probabilities.items()},
        "confidence": "experimental_unvalidated",
        "warning": "Independent football totals baseline only; not validated for betting decisions.",
    }
