"""Chronological, odds-free evaluation for independent sports predictions."""
import math
from collections import Counter, defaultdict

from independent_sports_predictor import _deduplicate_results, _time, predict_event

DRAW_CAPABLE_SPORTS = {"football"}


def _outcome(a, b, draw_capable):
    if a > b:
        return "participant_a"
    if a < b:
        return "participant_b"
    return "draw" if draw_capable else None


def _score(probabilities, actual, classes):
    p = max(1e-15, min(1.0, probabilities[actual]))
    return (
        -math.log(p),
        sum((probabilities[key] - (key == actual)) ** 2 for key in classes),
        max(classes, key=probabilities.get) == actual,
    )


def _summarize(rows):
    if not rows:
        return {"samples": 0, "log_loss": None, "brier_score": None, "accuracy": None}
    return {
        "samples": len(rows),
        "log_loss": round(sum(row[0] for row in rows) / len(rows), 6),
        "brier_score": round(sum(row[1] for row in rows) / len(rows), 6),
        "accuracy": round(sum(row[2] for row in rows) / len(rows), 6),
    }


def evaluate_walk_forward(results, *, min_team_matches=5, min_competition_results=20):
    """Predict each historical event from strictly earlier same-competition results.

    No bookmaker prices or market quotes are accepted or read by this function.
    """
    grouped = defaultdict(list)
    for row in results:
        try:
            key = (
                str(row["sport"]).strip().lower(),
                str(row["competition_id"]).strip().lower(),
                str(row["event_id"]).strip(),
            )
            start = _time(row["start_time"])
            if all(key):
                grouped[key].append((start, row))
        except (KeyError, TypeError, ValueError):
            continue

    events = []
    for versions in grouped.values():
        score_pairs = set()
        valid = []
        for start, row in versions:
            try:
                score_pairs.add((int(row["score_a"]), int(row["score_b"])))
                valid.append((start, row))
            except (KeyError, TypeError, ValueError):
                continue
        if len(score_pairs) == 1 and valid:
            events.append(min(valid, key=lambda item: item[0]))
    events.sort(key=lambda item: item[0])

    model_scores = defaultdict(list)
    baseline_scores = defaultdict(list)
    skipped = Counter()
    for kickoff, row in events:
        sport = str(row["sport"]).strip().lower()
        competition = str(row["competition_id"]).strip().lower()
        draw_capable = sport in DRAW_CAPABLE_SPORTS
        try:
            actual = _outcome(int(row["score_a"]), int(row["score_b"]), draw_capable)
        except (KeyError, TypeError, ValueError):
            skipped["invalid_score"] += 1
            continue
        if actual is None:
            skipped["tie_in_no_draw_sport"] += 1
            continue

        prior = [
            candidate for candidate in results
            if str(candidate.get("sport") or "").strip().lower() == sport
            and str(candidate.get("competition_id") or "").strip().lower() == competition
            and _time(candidate["start_time"]) < kickoff
        ]
        history = _deduplicate_results(prior, kickoff)
        if len(history) < min_competition_results:
            skipped["insufficient_prior_history"] += 1
            continue

        event = {
            "event_id": str(row["event_id"]), "sport": sport,
            "competition_id": competition, "start_time": row["start_time"],
            "participant_a": row["participant_a"], "participant_b": row["participant_b"],
        }
        prediction = predict_event(event, prior, min_team_matches=min_team_matches)
        if prediction.get("status") != "prediction_available":
            skipped[prediction.get("reason", "prediction_unavailable")] += 1
            continue

        classes = ("participant_a", "draw", "participant_b") if draw_capable else ("participant_a", "participant_b")
        probabilities = {key: float(prediction["probabilities"][key]) for key in classes}
        total = sum(probabilities.values())
        if total <= 0 or any(not math.isfinite(value) or value < 0 for value in probabilities.values()):
            skipped["invalid_probabilities"] += 1
            continue
        probabilities = {key: value / total for key, value in probabilities.items()}

        counts = Counter()
        for _, _, _, score_a, score_b in history:
            label = _outcome(score_a, score_b, draw_capable)
            if label in classes:
                counts[label] += 1
        denominator = sum(counts.values()) + len(classes)
        base_rate = {key: (counts[key] + 1) / denominator for key in classes}
        model_scores[sport].append(_score(probabilities, actual, classes))
        baseline_scores[sport].append(_score(base_rate, actual, classes))

    report = {}
    for sport in sorted(set(model_scores) | set(baseline_scores)):
        model = _summarize(model_scores[sport])
        baseline = _summarize(baseline_scores[sport])
        report[sport] = {
            "outcome_classes": ["participant_a", "draw", "participant_b"] if sport in DRAW_CAPABLE_SPORTS else ["participant_a", "participant_b"],
            "model": model,
            "historical_base_rate_baseline": baseline,
            "log_loss_improvement": (
                round(baseline["log_loss"] - model["log_loss"], 6)
                if model["log_loss"] is not None and baseline["log_loss"] is not None else None
            ),
        }
    return {
        "status": "completed",
        "method": "strict_chronological_walk_forward",
        "odds_used": False,
        "model_version": "independent_elo_v1",
        "events_considered": len(events),
        "by_sport": report,
        "skipped": dict(skipped),
        "warning": "Diagnostic only; not a betting selector. Require substantial out-of-sample evidence before deployment in slip decisions.",
    }
