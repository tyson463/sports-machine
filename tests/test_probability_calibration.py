import pytest

from probability_calibration import (
    apply_temperature,
    evaluate_temperature,
    fit_temperature,
)


def record(actual, probabilities):
    return {"actual": actual, "probabilities": probabilities}


def test_temperature_preserves_probability_sum():
    result = apply_temperature(
        {"home": 0.6, "draw": 0.25, "away": 0.15}, 1.4
    )
    assert sum(result.values()) == pytest.approx(1.0)
    assert all(0 <= value <= 1 for value in result.values())


def test_temperature_one_is_identity():
    original = {"home": 0.6, "draw": 0.25, "away": 0.15}
    assert apply_temperature(original, 1.0) == pytest.approx(original)


@pytest.mark.parametrize("temperature", [0, -1, float("nan"), float("inf"), True])
def test_invalid_temperature_rejected(temperature):
    with pytest.raises(ValueError):
        apply_temperature(
            {"home": 0.6, "draw": 0.25, "away": 0.15}, temperature
        )


def test_invalid_probability_vector_rejected():
    with pytest.raises(ValueError):
        apply_temperature({"home": 0.8, "draw": 0.3, "away": 0.1}, 1.0)


def test_fit_requires_minimum_training_sample():
    records = [record("home", {"home": 0.6, "draw": 0.25, "away": 0.15})]
    result = fit_temperature(records, min_samples=2)
    assert result["status"] == "insufficient_training_data"
    assert result["temperature"] is None


def test_fit_returns_research_only_status_and_metadata():
    records = [
        record("home", {"home": 0.55, "draw": 0.25, "away": 0.20}),
        record("away", {"home": 0.20, "draw": 0.25, "away": 0.55}),
        record("draw", {"home": 0.25, "draw": 0.50, "away": 0.25}),
    ]
    result = fit_temperature(records, min_samples=3, steps=31)
    assert result["status"] == "research_only_not_promoted"
    assert result["sample_size"] == 3
    assert 0.5 <= result["temperature"] <= 2.0


def test_holdout_evaluation_reports_proper_scores():
    records = [
        record("home", {"home": 0.6, "draw": 0.25, "away": 0.15}),
        record("draw", {"home": 0.25, "draw": 0.5, "away": 0.25}),
    ]
    result = evaluate_temperature(records, 1.2)
    assert result["status"] == "holdout_evaluated_not_promoted"
    assert result["sample_size"] == 2
    assert result["raw_log_loss"] > 0
    assert result["calibrated_log_loss"] > 0
    assert result["raw_brier_score"] > 0
    assert result["calibrated_brier_score"] > 0


def test_holdout_rejects_empty_sample():
    with pytest.raises(ValueError):
        evaluate_temperature([], 1.0)
