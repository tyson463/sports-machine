"""Independent, results-driven event predictions for the multi-sport pipeline.

This model uses only completed score observations from the same competition.
It deliberately does not read bookmaker prices or market quotes. It is an
experimental Elo baseline, not a validated betting model.
"""
from collections import defaultdict
from datetime import datetime, timezone
import math

DEFAULT_RATING = 1500.0
ELO_K = 24.0
ELO_SCALE = 400.0
MIN_TEAM_MATCHES = 5
MIN_COMPETITION_RESULTS = 20
# Only sports with a genuine draw outcome expose a third probability.
DRAW_CAPABLE_SPORTS = {"football", "cricket", "rugby_league", "rugby_union", "handball", "aussie_rules", "lacrosse"}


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


def predict_event(event, results, *, min_team_matches=MIN_TEAM_MATCHES):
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
    if not all((event_id, sport, competition, team_a, team_b)) or team_a.casefold() == team_b.casefold():
        raise ValueError("event identity and two distinct participants are required")
    if min_team_matches < 1:
        raise ValueError("min_team_matches must be positive")

    # Filter raw rows before de-duplication so no other sport or competition
    # can enter this rating pool.
    scoped_results = [
        row for row in results
        if str(row.get("sport") or "").strip().lower() == sport
        and str(row.get("competition_id") or "").strip().lower() == competition
    ]
    history = _deduplicate_results(scoped_results, kickoff)
    ratings = defaultdict(lambda: DEFAULT_RATING)
    appearances = defaultdict(int)
    draws = 0
    completed = 0
    for _, a, b, score_a, score_b in history:
        # Tied score records are not valid completed outcomes for formats
        # whose winner markets have no draw settlement (for example NBA).
        if score_a == score_b and sport not in DRAW_CAPABLE_SPORTS:
            continue
        expected_a = _expected(ratings[a], ratings[b])
        if score_a > score_b:
            actual_a = 1.0
        elif score_a < score_b:
            actual_a = 0.0
        else:
            actual_a = 0.5
            draws += 1
        ratings[a] += ELO_K * (actual_a - expected_a)
        ratings[b] += ELO_K * ((1.0 - actual_a) - (1.0 - expected_a))
        appearances[a] += 1
        appearances[b] += 1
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
    if appearances[team_a] < min_team_matches or appearances[team_b] < min_team_matches:
        return {
            "status": "insufficient_history",
            "reason": "participant_history_below_minimum",
            "historical_events": completed,
            "participant_a_matches": appearances[team_a],
            "participant_b_matches": appearances[team_b],
            "required_matches_per_participant": min_team_matches,
            "model_version": "independent_elo_v1",
            "probabilities": None,
        }

    expected_a = _expected(ratings[team_a], ratings[team_b])
    # A tied score is a valid third outcome only for sports whose match
    # result can settle as a draw. Never expose a draw selection for sports
    # such as basketball, tennis or baseball.
    draw_probability = draws / completed if sport in DRAW_CAPABLE_SPORTS else 0.0
    remaining = 1.0 - draw_probability
    probabilities = {
        "participant_a": round(remaining * expected_a, 6),
        "participant_b": round(remaining * (1.0 - expected_a), 6),
    }
    if sport in DRAW_CAPABLE_SPORTS:
        probabilities["draw"] = round(draw_probability, 6)
    pick_key = max(probabilities, key=probabilities.get)
    return {
        "status": "prediction_available",
        "model_version": "independent_elo_v1",
        "probability_source": "historical_results_only",
        "bookmaker_odds_used": False,
        "market_quotes_used": False,
        "historical_events": completed,
        "participant_a_matches": appearances[team_a],
        "participant_b_matches": appearances[team_b],
        "rating_a": round(ratings[team_a], 2),
        "rating_b": round(ratings[team_b], 2),
        "rating_difference": round(ratings[team_a] - ratings[team_b], 2),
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
