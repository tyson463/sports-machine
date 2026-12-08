from prediction_autopsy import prediction_autopsy, format_autopsy


def row(date, home, away, hp, dp, ap, version="v1"):
    return {
        "match_date": date, "home": home, "away": away,
        "home_prob": hp, "draw_prob": dp, "away_prob": ap,
        "model_version": version,
    }


def test_autopsy_computes_accuracy_and_proper_scores():
    rows = [
        row("2026-12-01", "A", "B", 0.7, 0.2, 0.1),
        row("2026-12-01", "C", "D", 0.2, 0.3, 0.5),
    ]
    results = {
        ("2026-12-01", "A", "B"): "home",
        ("2026-12-01", "C", "D"): "home",
    }
    result = prediction_autopsy(rows, results)
    assert result["sample_size"] == 2
    assert result["accuracy"] == 0.5
    assert result["mean_log_loss"] > 0
    assert result["mean_brier_score"] > 0
    assert len(result["misses"]) == 1


def test_invalid_probability_vector_is_skipped():
    rows = [row("2026-12-01", "A", "B", 0.9, 0.9, 0.1)]
    results = {("2026-12-01", "A", "B"): "home"}
    result = prediction_autopsy(rows, results)
    assert result["sample_size"] == 0
    assert result["skipped"][0]["reason"] == "Invalid probability vector"


def test_unsettled_matches_are_not_counted_as_failures():
    rows = [row("2026-12-01", "A", "B", 0.6, 0.2, 0.2)]
    result = prediction_autopsy(rows, {})
    assert result["sample_size"] == 0
    assert result["misses"] == []


def test_invalid_outcomes_are_skipped():
    rows = [row("2026-12-01", "A", "B", 0.6, 0.2, 0.2)]
    results = {("2026-12-01", "A", "B"): "unknown"}
    result = prediction_autopsy(rows, results)
    assert result["sample_size"] == 0
    assert result["skipped"][0]["reason"] == "Invalid settled outcome"


def test_formatter_explains_small_or_empty_sample():
    result = prediction_autopsy([], {})
    assert "no performance claim" in format_autopsy(result)[-1].lower()
