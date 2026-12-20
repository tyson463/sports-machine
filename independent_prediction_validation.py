"""Chronological, odds-free evaluation for independent sports predictions."""
import math
import random
from collections import Counter, defaultdict

from independent_sports_predictor import (
    _time, predict_event, predict_football_total_goals,
)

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



def _paired_bootstrap_ci(improvements, *, replicates=1000, seed=1729):
    """Percentile CI for paired baseline-minus-model per-event loss differences."""
    values = [float(value) for value in improvements if math.isfinite(float(value))]
    count = len(values)
    if count < 2:
        return {
            "samples": count, "mean": None, "lower": None, "upper": None,
            "confidence_level": 0.95, "method": "paired_bootstrap_percentile",
            "replicates": replicates,
        }
    rng = random.Random(seed)
    means = []
    for _ in range(replicates):
        means.append(sum(rng.choices(values, k=count)) / count)
    means.sort()

    def percentile(probability):
        position = (len(means) - 1) * probability
        lower_index = int(math.floor(position))
        upper_index = int(math.ceil(position))
        if lower_index == upper_index:
            return means[lower_index]
        fraction = position - lower_index
        return means[lower_index] * (1 - fraction) + means[upper_index] * fraction

    return {
        "samples": count,
        "mean": round(sum(values) / count, 6),
        "lower": round(percentile(0.025), 6),
        "upper": round(percentile(0.975), 6),
        "confidence_level": 0.95,
        "method": "paired_bootstrap_percentile",
        "replicates": replicates,
    }


def _index_prior_results(results):
    """Index and sort raw observations once so walk-forward evaluation is O(N log N)."""
    indexed = defaultdict(list)
    for row in results:
        try:
            key = (
                str(row["sport"]).strip().lower(),
                str(row["competition_id"]).strip().lower(),
            )
            start = _time(row["start_time"])
            if all(key):
                indexed[key].append((start, row))
        except (KeyError, TypeError, ValueError):
            continue
    for bucket in indexed.values():
        bucket.sort(key=lambda item: item[0])
    return indexed


def _prior_rows_for_event(indexed, cursors, accumulated, versions_by_competition, key, kickoff):
    """Advance a competition cursor and incrementally maintain clean prior history.

    Rows sharing a timestamp are evaluated as one batch so conflicting score
    versions for the same event are discarded before any later kickoff can use
    them. This preserves the strict-before-kickoff rule without re-deduplicating
    the entire accumulated competition history for every fixture.
    """
    bucket = indexed.get(key, [])
    position = cursors[key]
    prior = accumulated[key]
    versions = versions_by_competition[key]

    while position < len(bucket) and bucket[position][0] < kickoff:
        timestamp = bucket[position][0]
        batch = []
        while position < len(bucket) and bucket[position][0] == timestamp and timestamp < kickoff:
            batch.append(bucket[position][1])
            position += 1

        updates = {}
        for row in batch:
            try:
                event_key = (
                    str(row["event_id"]).strip(),
                    str(row["sport"]).strip().lower(),
                    str(row["competition_id"]).strip().lower(),
                )
                score_pair = (int(row["score_a"]), int(row["score_b"]))
                a = str(row["participant_a"]).strip()
                b = str(row["participant_b"]).strip()
                if not all(event_key) or not a or not b or a.casefold() == b.casefold():
                    continue
                if min(score_pair) < 0:
                    continue
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            state = updates.setdefault(event_key, {"scores": set(), "row": row})
            state["scores"].add(score_pair)

        for event_key, update in updates.items():
            existing = versions.get(event_key)
            scores = set(existing["scores"]) if existing else set()
            scores.update(update["scores"])
            old_entry = existing.get("entry") if existing else None
            if old_entry is not None and old_entry in prior:
                prior.remove(old_entry)
            entry = None
            if len(scores) == 1:
                row = update["row"]
                score_a, score_b = next(iter(scores))
                entry = (
                    timestamp,
                    str(row["participant_a"]).strip(),
                    str(row["participant_b"]).strip(),
                    score_a,
                    score_b,
                )
                prior.append(entry)
            versions[event_key] = {"scores": scores, "entry": entry}

    cursors[key] = position
    return prior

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
    prior_index = _index_prior_results(results)
    prior_cursors, accumulated_prior, prior_versions = Counter(), defaultdict(list), defaultdict(dict)

    model_scores = defaultdict(list)
    baseline_scores = defaultdict(list)
    paired_log_loss_improvements = defaultdict(list)
    paired_brier_improvements = defaultdict(list)
    signal_scores = defaultdict(list)
    signal_baseline_scores = defaultdict(list)
    signal_probability_sums = defaultdict(float)
    signal_side_wins = Counter()
    signal_observations = Counter()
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

        prior = _prior_rows_for_event(
            prior_index, prior_cursors, accumulated_prior, prior_versions, (sport, competition), kickoff
        )
        history = prior
        if len(history) < min_competition_results:
            skipped["insufficient_prior_history"] += 1
            continue

        event = {
            "event_id": str(row["event_id"]), "sport": sport,
            "competition_id": competition, "start_time": row["start_time"],
            "participant_a": row["participant_a"], "participant_b": row["participant_b"],
        }
        prediction = predict_event(
            event, prior, min_team_matches=min_team_matches,
            prepared_history=history,
        )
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
        model_score = _score(probabilities, actual, classes)
        baseline_score = _score(base_rate, actual, classes)
        model_scores[sport].append(model_score)
        baseline_scores[sport].append(baseline_score)
        paired_log_loss_improvements[sport].append(baseline_score[0] - model_score[0])
        paired_brier_improvements[sport].append(baseline_score[1] - model_score[1])

        intelligence_layers = (
            prediction.get("recent_form_intelligence") or {},
            prediction.get("match_intelligence") or {},
        )
        for intelligence in intelligence_layers:
            for signal in intelligence.get("signals", []):
                signal_type = signal.get("type")
                side = signal.get("side")
                if not signal_type or side not in {"a", "b"}:
                    continue
                selected_class = "participant_a" if side == "a" else "participant_b"
                selected_probability = probabilities[selected_class]
                signal_probabilities = {
                    "signal_side": selected_probability,
                    "other": 1.0 - selected_probability,
                }
                signal_actual = "signal_side" if actual == selected_class else "other"
                signal_baseline_probability = base_rate[selected_class]
                signal_base = {
                    "signal_side": signal_baseline_probability,
                    "other": 1.0 - signal_baseline_probability,
                }
                key = (sport, signal_type)
                signal_scores[key].append(_score(
                    signal_probabilities, signal_actual, ("signal_side", "other")
                ))
                signal_baseline_scores[key].append(_score(
                    signal_base, signal_actual, ("signal_side", "other")
                ))
                signal_probability_sums[key] += selected_probability
                signal_observations[key] += 1
                if signal_actual == "signal_side":
                    signal_side_wins[key] += 1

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
            "paired_log_loss_improvement_95ci": _paired_bootstrap_ci(
                paired_log_loss_improvements[sport]
            ),
            "paired_brier_improvement_95ci": _paired_bootstrap_ci(
                paired_brier_improvements[sport]
            ),
        }
    signal_report = {}
    for (sport, signal_type) in sorted(signal_scores):
        rows = signal_scores[(sport, signal_type)]
        baseline_rows = signal_baseline_scores[(sport, signal_type)]
        model_metrics = _summarize(rows)
        baseline_metrics = _summarize(baseline_rows)
        count = signal_observations[(sport, signal_type)]
        signal_report.setdefault(sport, {})[signal_type] = {
            "samples": count,
            "signal_side_win_rate": round(signal_side_wins[(sport, signal_type)] / count, 6) if count else None,
            "mean_model_probability_for_signal_side": round(signal_probability_sums[(sport, signal_type)] / count, 6) if count else None,
            "signal_side_model": model_metrics,
            "historical_base_rate_baseline": baseline_metrics,
            "log_loss_improvement_vs_base_rate": (
                round(baseline_metrics["log_loss"] - model_metrics["log_loss"], 6)
                if model_metrics["log_loss"] is not None and baseline_metrics["log_loss"] is not None else None
            ),
            "paired_log_loss_improvement_95ci": _paired_bootstrap_ci([
                baseline[0] - model[0] for baseline, model in zip(baseline_rows, rows)
            ]),
            "paired_brier_improvement_95ci": _paired_bootstrap_ci([
                baseline[1] - model[1] for baseline, model in zip(baseline_rows, rows)
            ]),
        }

    return {
        "status": "completed",
        "method": "strict_chronological_walk_forward",
        "odds_used": False,
        "model_version": "independent_elo_v1",
        "events_considered": len(events),
        "by_sport": report,
        "recent_form_signal_evaluation": signal_report,
        "skipped": dict(skipped),
        "warning": "Diagnostic only; not a betting selector. Require substantial out-of-sample evidence before deployment in slip decisions.",
    }


def evaluate_football_totals_walk_forward_many(
    results, *, lines=(0.5, 1.5, 2.5, 3.5, 4.5),
    min_team_matches=5, min_competition_results=20,
):
    """Evaluate several football totals lines while sharing chronological preparation."""
    normalized_lines = []
    for line in lines:
        if isinstance(line, bool) or not isinstance(line, (int, float)) or not math.isfinite(float(line)):
            raise ValueError("line must be a finite number")
        if abs(float(line) - round(float(line))) < 1e-9:
            raise ValueError("walk-forward totals evaluation requires a half-goal line to avoid pushes")
        normalized_lines.append(float(line))

    # Event grouping, version conflict checks, chronological ordering, prior index,
    # cursor advancement, and deduplicated histories are independent of the line.
    grouped = defaultdict(list)
    for row in results:
        try:
            if str(row["sport"]).strip().lower() != "football":
                continue
            key = (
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
        pairs, valid = set(), []
        for start, row in versions:
            try:
                pairs.add((int(row["score_a"]), int(row["score_b"])))
                valid.append((start, row))
            except (KeyError, TypeError, ValueError):
                continue
        if len(pairs) == 1 and valid:
            events.append(min(valid, key=lambda item: item[0]))
    events.sort(key=lambda item: item[0])

    prior_index = _index_prior_results(results)
    prior_cursors, accumulated_prior, prior_versions = Counter(), defaultdict(list), defaultdict(dict)
    prepared = []
    insufficient_prior_history = 0
    for kickoff, row in events:
        try:
            goals = int(row["score_a"]) + int(row["score_b"])
        except (KeyError, TypeError, ValueError):
            continue
        competition = str(row["competition_id"]).strip().lower()
        prior = _prior_rows_for_event(
            prior_index, prior_cursors, accumulated_prior, prior_versions, ("football", competition), kickoff
        )
        # Keep an immutable cutoff-specific snapshot; later cursor advances
        # must not mutate histories already prepared for earlier fixtures.
        history = list(prior)
        if len(history) < min_competition_results:
            insufficient_prior_history += 1
            continue
        event = {
            "event_id": str(row["event_id"]), "sport": "football",
            "competition_id": competition, "start_time": row["start_time"],
            "participant_a": row["participant_a"], "participant_b": row["participant_b"],
        }
        # Snapshot the mutable cursor bucket now; later events append newer results.
        prepared.append((event, list(prior), history, goals))

    reports = {}
    for line in normalized_lines:
        model_scores, baseline_scores = [], []
        paired_log_loss_improvements, paired_brier_improvements = [], []
        skipped = Counter()
        if insufficient_prior_history:
            skipped["insufficient_prior_history"] = insufficient_prior_history
        for event, prior, history, goals in prepared:
            actual = "over" if goals > line else "under"
            prediction = predict_football_total_goals(
                event, prior, line=line, min_team_matches=min_team_matches,
                min_competition_results=min_competition_results,
                prepared_history=history,
            )
            if prediction.get("status") != "prediction_available":
                skipped[prediction.get("reason", "prediction_unavailable")] += 1
                continue
            probabilities = {
                "over": float(prediction["probabilities"]["over"]),
                "under": float(prediction["probabilities"]["under"]),
            }
            total = sum(probabilities.values())
            if total <= 0 or any(not math.isfinite(value) or value < 0 for value in probabilities.values()):
                skipped["invalid_probabilities"] += 1
                continue
            probabilities = {key: value / total for key, value in probabilities.items()}
            prior_over = sum(score_a + score_b > line for _, _, _, score_a, score_b in history)
            prior_count = len(history)
            base = {
                "over": (prior_over + 1) / (prior_count + 2),
                "under": (prior_count - prior_over + 1) / (prior_count + 2),
            }
            classes = ("over", "under")
            model_score = _score(probabilities, actual, classes)
            baseline_score = _score(base, actual, classes)
            model_scores.append(model_score)
            baseline_scores.append(baseline_score)
            paired_log_loss_improvements.append(baseline_score[0] - model_score[0])
            paired_brier_improvements.append(baseline_score[1] - model_score[1])

        model = _summarize(model_scores)
        baseline = _summarize(baseline_scores)
        reports[line] = {
            "status": "completed",
            "method": "strict_chronological_walk_forward",
            "market": "football_match_totals",
            "line": line,
            "odds_used": False,
            "model_version": "football_poisson_totals_v1",
            "model": model,
            "historical_base_rate_baseline": baseline,
            "log_loss_improvement": (
                round(baseline["log_loss"] - model["log_loss"], 6)
                if model["log_loss"] is not None and baseline["log_loss"] is not None else None
            ),
            "paired_log_loss_improvement_95ci": _paired_bootstrap_ci(paired_log_loss_improvements),
            "paired_brier_improvement_95ci": _paired_bootstrap_ci(paired_brier_improvements),
            "skipped": dict(skipped),
            "warning": "Experimental independent totals baseline; not a betting recommendation.",
        }
    return reports


def evaluate_football_totals_walk_forward(
    results, *, line=2.5, min_team_matches=5, min_competition_results=20
):
    """Evaluate one football totals line using the shared multi-line evaluator."""
    return evaluate_football_totals_walk_forward_many(
        results, lines=(line,), min_team_matches=min_team_matches,
        min_competition_results=min_competition_results,
    )[float(line)]
