"""Research-only temperature calibration for three-way football forecasts.

Fit only on an earlier chronological training window. Evaluate on a later,
untouched holdout window. A fitted temperature is not automatically approved
for live selection or slip generation.
"""
from __future__ import annotations

import math

OUTCOMES = ("home", "draw", "away")
EPSILON = 1e-15


def _probability_vector(values, *, field="probabilities"):
    if not isinstance(values, dict) or set(values) != set(OUTCOMES):
        raise ValueError(
            f"{field} must contain exactly home, draw and away probabilities"
        )
    normalized = {}
    for outcome in OUTCOMES:
        value = values[outcome]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{field}.{outcome} must be a finite number")
        value = float(value)
        if not math.isfinite(value) or value < 0 or value > 1:
            raise ValueError(f"{field}.{outcome} must be between 0 and 1")
        normalized[outcome] = value
    total = sum(normalized.values())
    if total <= 0 or abs(total - 1.0) > 1e-6:
        raise ValueError(f"{field} must sum to 1")
    return {key: value / total for key, value in normalized.items()}


def _validate_record(record):
    if not isinstance(record, dict):
        raise ValueError("Each calibration record must be an object")
    actual = record.get("actual")
    if actual not in OUTCOMES:
        raise ValueError("Each record must have actual home, draw or away")
    return _probability_vector(record.get("probabilities")), actual


def apply_temperature(probabilities, temperature):
    """Apply multiclass temperature scaling to one probability vector."""
    if (
        isinstance(temperature, bool)
        or not isinstance(temperature, (int, float))
        or not math.isfinite(temperature)
        or temperature <= 0
    ):
        raise ValueError("temperature must be a finite positive number")
    vector = _probability_vector(probabilities)
    logits = {
        key: math.log(max(value, EPSILON)) / float(temperature)
        for key, value in vector.items()
    }
    peak = max(logits.values())
    scaled = {key: math.exp(value - peak) for key, value in logits.items()}
    total = sum(scaled.values())
    return {key: value / total for key, value in scaled.items()}


def _mean_log_loss(records, temperature=1.0):
    losses = []
    for record in records:
        probabilities, actual = _validate_record(record)
        adjusted = apply_temperature(probabilities, temperature)
        losses.append(-math.log(max(adjusted[actual], EPSILON)))
    return sum(losses) / len(losses)


def fit_temperature(
    training_records,
    *,
    min_samples=100,
    min_temperature=0.50,
    max_temperature=2.00,
    steps=151,
):
    """Fit one temperature on caller-supplied training records only.

    The caller is responsible for supplying a strictly earlier time window
    than the eventual evaluation/holdout set. The result remains research-only.
    """
    if not isinstance(training_records, list):
        raise ValueError("training_records must be a list")
    if not isinstance(min_samples, int) or isinstance(min_samples, bool) or min_samples < 2:
        raise ValueError("min_samples must be an integer of at least 2")
    if len(training_records) < min_samples:
        return {
            "status": "insufficient_training_data",
            "sample_size": len(training_records),
            "required_sample_size": min_samples,
            "temperature": None,
        }
    if (
        isinstance(min_temperature, bool)
        or isinstance(max_temperature, bool)
        or not isinstance(min_temperature, (int, float))
        or not isinstance(max_temperature, (int, float))
        or not math.isfinite(min_temperature)
        or not math.isfinite(max_temperature)
        or min_temperature <= 0
        or max_temperature <= min_temperature
    ):
        raise ValueError("temperature bounds must be finite, positive and ordered")
    if not isinstance(steps, int) or isinstance(steps, bool) or steps < 2:
        raise ValueError("steps must be an integer of at least 2")

    # Validate the complete training sample before searching.
    for record in training_records:
        _validate_record(record)

    raw_loss = _mean_log_loss(training_records)
    best_temperature = 1.0
    best_loss = raw_loss
    for index in range(steps):
        temperature = min_temperature + (
            (max_temperature - min_temperature) * index / (steps - 1)
        )
        loss = _mean_log_loss(training_records, temperature)
        if loss < best_loss:
            best_temperature, best_loss = temperature, loss

    return {
        "status": "research_only_not_promoted",
        "sample_size": len(training_records),
        "temperature": round(best_temperature, 6),
        "training_raw_log_loss": round(raw_loss, 8),
        "training_calibrated_log_loss": round(best_loss, 8),
        "training_log_loss_improvement": round(raw_loss - best_loss, 8),
        "warning": (
            "Evaluate this fitted temperature on a later untouched holdout. "
            "Do not use training performance as evidence of live accuracy."
        ),
    }


def evaluate_temperature(holdout_records, temperature):
    """Evaluate a frozen temperature on an untouched holdout sample."""
    if not isinstance(holdout_records, list) or not holdout_records:
        raise ValueError("holdout_records must be a non-empty list")
    for record in holdout_records:
        _validate_record(record)

    raw_log_loss = _mean_log_loss(holdout_records)
    calibrated_log_loss = _mean_log_loss(holdout_records, temperature)
    raw_brier, calibrated_brier = [], []
    for record in holdout_records:
        probabilities, actual = _validate_record(record)
        calibrated = apply_temperature(probabilities, temperature)
        raw_brier.append(sum(
            (probabilities[key] - (1.0 if key == actual else 0.0)) ** 2
            for key in OUTCOMES
        ))
        calibrated_brier.append(sum(
            (calibrated[key] - (1.0 if key == actual else 0.0)) ** 2
            for key in OUTCOMES
        ))
    count = len(holdout_records)
    return {
        "status": "holdout_evaluated_not_promoted",
        "sample_size": count,
        "temperature": float(temperature),
        "raw_log_loss": round(raw_log_loss, 8),
        "calibrated_log_loss": round(calibrated_log_loss, 8),
        "log_loss_improvement": round(raw_log_loss - calibrated_log_loss, 8),
        "raw_brier_score": round(sum(raw_brier) / count, 8),
        "calibrated_brier_score": round(sum(calibrated_brier) / count, 8),
        "brier_score_improvement": round(
            (sum(raw_brier) - sum(calibrated_brier)) / count, 8
        ),
        "warning": (
            "Holdout metrics are descriptive. Require adequate sample size, "
            "chronological integrity and comparison with a bookmaker baseline "
            "before considering promotion."
        ),
    }
