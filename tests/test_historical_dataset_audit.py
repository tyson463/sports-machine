from historical_dataset_audit import audit_historical_dataset, format_audit


def row(date="2026-12-01", home="A", away="B", hp=0.6, dp=0.25, ap=0.15, version="v1", picked_at="2026-11-30 12:00 UTC"):
    return {
        "match_date": date, "home": home, "away": away,
        "home_prob": hp, "draw_prob": dp, "away_prob": ap,
        "model_version": version, "picked_at": picked_at,
    }


def test_empty_archive_is_not_reported_as_ready():
    result = audit_historical_dataset([], {})
    assert result["status"] == "insufficient_historical_data"
    assert result["matched_valid_predictions"] == 0
    assert "No accuracy" in "\n".join(format_audit(result))


def test_counts_only_valid_settled_probability_records():
    rows = [
        row(),
        row(date="2026-12-02", home="C", away="D", hp=1.4, dp=0, ap=0),
        row(date="2026-12-03", home="E", away="F"),
    ]
    results = {
        ("2026-12-01", "A", "B"): "home",
        ("2026-12-02", "C", "D"): "home",
        ("2026-12-03", "E", "F"): "away",
    }
    result = audit_historical_dataset(rows, results)
    assert result["archived_rows"] == 3
    assert result["unique_fixtures"] == 3
    assert result["valid_probability_rows"] == 2
    assert result["settled_fixtures"] == 3
    assert result["matched_valid_predictions"] == 2


def test_unsettled_fixture_is_not_counted_as_prediction_failure():
    result = audit_historical_dataset([row()], {})
    assert result["fixtures_missing_results"] == 1
    assert result["settled_fixtures"] == 0
    assert result["matched_valid_predictions"] == 0


def test_duplicate_fixtures_are_counted_once_for_settled_coverage():
    rows = [row(), row(version="v2", hp=0.55, dp=0.3, ap=0.15)]
    result = audit_historical_dataset(
        rows, {("2026-12-01", "A", "B"): "home"}
    )
    assert result["unique_fixtures"] == 1
    assert result["settled_fixtures"] == 1
    assert result["duplicate_fixture_groups"] == 1
    assert result["conflicting_duplicate_groups"] == 1
    assert result["ambiguous_prediction_fixtures"] == 1
    assert result["matched_valid_predictions"] == 0


def test_fixture_matching_ignores_team_case_and_repeated_whitespace():
    result = audit_historical_dataset(
        [row(home="  Arsenal   FC ")],
        {("2026-12-01", "arsenal fc", "b"): "home"},
    )
    assert result["settled_fixtures"] == 1
    assert result["matched_valid_predictions"] == 1


def test_conflicting_result_sources_are_not_scored():
    result = audit_historical_dataset(
        [row()],
        {
            ("2026-12-01", "A", "B"): "home",
            ("2026-12-01", " a ", "b"): "draw",
        },
    )
    assert result["conflicting_result_groups"] == 1
    assert result["settled_fixtures"] == 0
    assert result["matched_valid_predictions"] == 0


def test_identical_duplicate_forecasts_are_deduplicated_for_coverage():
    result = audit_historical_dataset(
        [row(), row()],
        {("2026-12-01", "A", "B"): "home"},
    )
    assert result["duplicate_fixture_groups"] == 1
    assert result["conflicting_duplicate_groups"] == 0
    assert result["matched_valid_predictions"] == 1


def test_invalid_result_value_is_not_scored():
    result = audit_historical_dataset(
        [row()], {("2026-12-01", "A", "B"): "pending"}
    )
    assert result["invalid_result_values"] == 1
    assert result["matched_valid_predictions"] == 0


def test_rejects_wrong_input_types():
    import pytest
    with pytest.raises(ValueError):
        audit_historical_dataset({}, {})


def test_mixed_valid_and_invalid_result_observations_are_disputed():
    result = audit_historical_dataset(
        [row()],
        {
            ("2026-12-01", "A", "B"): "home",
            ("2026-12-01", " a ", "b"): "pending",
        },
    )
    assert result["conflicting_result_groups"] == 1
    assert result["invalid_result_values"] == 1
    assert result["matched_valid_predictions"] == 0



def test_same_day_forecast_is_not_claimed_as_pre_match_without_kickoff_time():
    result = audit_historical_dataset(
        [row(picked_at="2026-12-01 08:00 UTC")],
        {("2026-12-01", "A", "B"): "home"},
    )
    assert result["matched_valid_predictions"] == 1
    assert result["verified_pre_match_predictions"] == 0
    assert result["same_day_timing_unverified_settled"] == 1
    assert result["status"] == "insufficient_historical_data"


def test_forecast_after_match_date_is_excluded_from_verified_pre_match():
    result = audit_historical_dataset(
        [row(picked_at="2026-12-02 08:00 UTC")],
        {("2026-12-01", "A", "B"): "home"},
    )
    assert result["post_match_forecasts_settled"] == 1
    assert result["verified_pre_match_predictions"] == 0


def test_prior_day_forecast_is_date_verified_pre_match():
    result = audit_historical_dataset(
        [row(picked_at="2026-11-30 08:00 UTC")],
        {("2026-12-01", "A", "B"): "home"},
    )
    assert result["verified_pre_match_predictions"] == 1


def test_missing_forecast_timestamp_is_not_pre_match_verified():
    result = audit_historical_dataset(
        [row(picked_at="")],
        {("2026-12-01", "A", "B"): "home"},
    )
    assert result["missing_or_invalid_timing_settled"] == 1
    assert result["verified_pre_match_predictions"] == 0


def test_fixture_matching_ignores_accents_and_punctuation():
    result = audit_historical_dataset(
        [row(home="Atlético-Madrid", away="Real Madrid")],
        {("2026-12-01", "ATLETICO MADRID", "Real-Madrid"): "home"},
    )
    assert result["settled_fixtures"] == 1
    assert result["matched_valid_predictions"] == 1
