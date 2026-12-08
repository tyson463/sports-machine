"""Prediction autopsy: compare archived probabilities with settled outcomes.

This module measures forecast quality, not betting profitability. It does not
change model parameters or promote a model.
"""

from math import isfinite, log

OUTCOMES = ("home", "draw", "away")


def _probabilities(row):
    values = {}
    for outcome in OUTCOMES:
        try:
            value = float(row[f"{outcome}_prob"])
        except (KeyError, TypeError, ValueError):
            return None
        if not isfinite(value) or value < 0 or value > 1:
            return None
        values[outcome] = value
    total = sum(values.values())
    if total <= 0 or abs(total - 1.0) > 0.02:
        return None
    return {key: value / total for key, value in values.items()}


def prediction_autopsy(rows, results):
    """Return proper-scoring-rule metrics and inspectable misses.

    rows are archived pick CSV dictionaries. results maps
    (YYYY-MM-DD, home, away) to home/draw/away.
    """
    if not isinstance(rows, list) or not isinstance(results, dict):
        raise ValueError("rows must be a list and results must be a dictionary")

    settled = []
    skipped = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            skipped.append({"index": index, "reason": "Malformed pick row"})
            continue
        key = (row.get("match_date"), row.get("home"), row.get("away"))
        actual = results.get(key)
        if actual is None:
            continue
        if actual not in OUTCOMES:
            skipped.append({"index": index, "reason": "Invalid settled outcome"})
            continue
        probs = _probabilities(row)
        if probs is None:
            skipped.append({"index": index, "reason": "Invalid probability vector"})
            continue
        predicted = max(probs, key=probs.get)
        settled.append({
            "key": key,
            "actual": actual,
            "predicted": predicted,
            "probabilities": probs,
            "hit": predicted == actual,
            "model_version": row.get("model_version", ""),
        })

    count = len(settled)
    if not count:
        return {
            "sample_size": 0,
            "accuracy": None,
            "mean_log_loss": None,
            "mean_brier_score": None,
            "calibration": [],
            "misses": [],
            "skipped": skipped,
            "warning": "No valid settled predictions; no performance claim can be made.",
        }

    log_losses = []
    brier_scores = []
    calibration = {i: {"count": 0, "confidence_sum": 0.0, "correct": 0}
                   for i in range(10)}
    misses = []

    for record in settled:
        probs = record["probabilities"]
        actual = record["actual"]
        confidence = max(probs.values())
        log_losses.append(-log(max(probs[actual], 1e-15)))
        brier_scores.append(sum(
            (probs[outcome] - (1.0 if outcome == actual else 0.0)) ** 2
            for outcome in OUTCOMES
        ))
        bucket = min(int(confidence * 10), 9)
        calibration[bucket]["count"] += 1
        calibration[bucket]["confidence_sum"] += confidence
        calibration[bucket]["correct"] += int(record["hit"])
        if not record["hit"]:
            misses.append({
                "match": " v ".join(str(part) for part in record["key"][1:]),
                "date": record["key"][0],
                "predicted": record["predicted"],
                "actual": actual,
                "predicted_probability": round(probs[record["predicted"]], 4),
                "actual_probability": round(probs[actual], 4),
                "model_version": record["model_version"],
            })

    bins = []
    for index, bucket in calibration.items():
        if bucket["count"]:
            bins.append({
                "range": f"{index / 10:.0%}-{(index + 1) / 10:.0%}",
                "count": bucket["count"],
                "mean_confidence": round(
                    bucket["confidence_sum"] / bucket["count"], 4
                ),
                "observed_accuracy": round(
                    bucket["correct"] / bucket["count"], 4
                ),
            })

    return {
        "sample_size": count,
        "accuracy": round(sum(r["hit"] for r in settled) / count, 4),
        "mean_log_loss": round(sum(log_losses) / count, 6),
        "mean_brier_score": round(sum(brier_scores) / count, 6),
        "calibration": bins,
        "misses": misses,
        "skipped": skipped,
        "warning": (
            "Descriptive sample only. Check sample size, time period, "
            "data completeness and model version before drawing conclusions."
        ),
    }


def format_autopsy(result):
    lines = [
        "# Prediction Autopsy",
        f"Valid settled predictions: {result['sample_size']}",
    ]
    if not result["sample_size"]:
        lines.append(result["warning"])
        return lines
    lines.extend([
        f"Accuracy: {result['accuracy']:.1%}",
        f"Mean log loss: {result['mean_log_loss']:.4f} (lower is better)",
        f"Mean Brier score: {result['mean_brier_score']:.4f} (lower is better)",
        "",
        "Calibration by predicted-confidence band:",
    ])
    if result["calibration"]:
        for bucket in result["calibration"]:
            lines.append(
                f"- {bucket['range']}: n={bucket['count']}, "
                f"confidence={bucket['mean_confidence']:.1%}, "
                f"observed accuracy={bucket['observed_accuracy']:.1%}"
            )
    else:
        lines.append("- No populated bins")
    lines.append("")
    lines.append("Misses:")
    if result["misses"]:
        for miss in result["misses"][:20]:
            lines.append(
                f"- {miss['date']} {miss['match']}: "
                f"predicted {miss['predicted']} "
                f"({miss['predicted_probability']:.1%}), "
                f"actual {miss['actual']} "
                f"({miss['actual_probability']:.1%}), "
                f"model {miss['model_version'] or 'unknown'}"
            )
    else:
        lines.append("- No misses in this sample")
    lines.extend(["", result["warning"]])
    return lines
