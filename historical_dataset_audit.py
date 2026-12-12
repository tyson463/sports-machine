"""Audit whether archived Sports Machine forecasts support a real backtest.

This is a data-readiness check, not a prediction or performance claim.
"""
from collections import defaultdict
from math import isfinite

OUTCOMES = ("home", "draw", "away")


def _normalise_fixture_part(value):
    if not isinstance(value, str) or not value.strip():
        return None
    return " ".join(value.split()).casefold()


def _normalise_fixture_key(key):
    if not isinstance(key, (tuple, list)) or len(key) != 3:
        return None
    date, home, away = key
    parts = (
        _normalise_fixture_part(date),
        _normalise_fixture_part(home),
        _normalise_fixture_part(away),
    )
    return parts if all(parts) else None


def _valid_probability_vector(row):
    values = []
    for key in ("home_prob", "draw_prob", "away_prob"):
        value = row.get(key)
        try:
            number = float(value)
        except (TypeError, ValueError):
            return False
        if not isfinite(number) or number < 0 or number > 1:
            return False
        values.append(number)
    return abs(sum(values) - 1.0) <= 0.02


def audit_historical_dataset(rows, results):
    if not isinstance(rows, list) or not isinstance(results, dict):
        raise ValueError("rows must be a list and results must be a dictionary")

    normalised_results = defaultdict(set)
    malformed_result_keys = 0
    for key, outcome in results.items():
        normalised = _normalise_fixture_key(key)
        if normalised is None:
            malformed_result_keys += 1
            continue
        if outcome in OUTCOMES:
            normalised_results[normalised].add(outcome)
        else:
            normalised_results[normalised].add(f"__INVALID__:{outcome!r}")

    fixtures = defaultdict(list)
    malformed = 0
    valid_probability_rows = 0

    for row in rows:
        if not isinstance(row, dict):
            malformed += 1
            continue
        date, home, away = (
            row.get("match_date"), row.get("home"), row.get("away")
        )
        key = _normalise_fixture_key((date, home, away))
        if key is None:
            malformed += 1
            continue
        valid_probs = _valid_probability_vector(row)
        valid_probability_rows += int(valid_probs)
        fixtures[key].append({
            "valid_probabilities": valid_probs,
            "model_version": str(row.get("model_version") or ""),
            "probability_vector": tuple(
                str(row.get(field)) for field in
                ("home_prob", "draw_prob", "away_prob")
            ),
        })

    settled_fixture_count = 0
    matched_valid_predictions = 0
    missing_results = 0
    invalid_result_values = 0
    conflicting_result_groups = 0
    ambiguous_prediction_fixtures = 0

    for key, records in fixtures.items():
        observed_results = normalised_results.get(key)
        if not observed_results:
            missing_results += 1
            continue
        valid_outcomes = observed_results.intersection(OUTCOMES)
        has_invalid = any(str(value).startswith("__INVALID__:") for value in observed_results)
        if has_invalid:
            invalid_result_values += 1
        if len(valid_outcomes) > 1 or (has_invalid and valid_outcomes):
            conflicting_result_groups += 1
            continue
        if not valid_outcomes:
            if not has_invalid:
                missing_results += 1
            continue
        settled_fixture_count += 1

        signatures = {
            (record["model_version"], record["probability_vector"])
            for record in records
        }
        if len(signatures) > 1:
            ambiguous_prediction_fixtures += 1
            continue
        if any(record["valid_probabilities"] for record in records):
            matched_valid_predictions += 1

    duplicate_fixtures = {
        key: records for key, records in fixtures.items() if len(records) > 1
    }
    conflicting_probability_records = 0
    for records in duplicate_fixtures.values():
        signatures = {
            (record["model_version"], record["probability_vector"])
            for record in records
        }
        if len(signatures) > 1:
            conflicting_probability_records += 1

    total_fixtures = len(fixtures)
    return {
        "status": (
            "ready_for_review" if matched_valid_predictions >= 100
            else "insufficient_historical_data"
        ),
        "archived_rows": len(rows),
        "malformed_rows": malformed,
        "malformed_result_keys": malformed_result_keys,
        "unique_fixtures": total_fixtures,
        "duplicate_fixture_groups": len(duplicate_fixtures),
        "conflicting_duplicate_groups": conflicting_probability_records,
        "ambiguous_prediction_fixtures": ambiguous_prediction_fixtures,
        "valid_probability_rows": valid_probability_rows,
        "settled_fixtures": settled_fixture_count,
        "matched_valid_predictions": matched_valid_predictions,
        "fixtures_missing_results": missing_results,
        "invalid_result_values": invalid_result_values,
        "conflicting_result_groups": conflicting_result_groups,
        "minimum_sample_target": 100,
        "warning": (
            "This audit checks coverage only. Before evaluating performance, "
            "deduplicate fixtures, preserve forecast timestamps, verify that "
            "each forecast predates kickoff, split chronologically, and compare "
            "against bookmaker probabilities."
        ),
    }


def format_audit(report):
    lines = [
        "# Historical Forecast Data Audit",
        f"Status: {report['status']}",
        f"Archived rows: {report['archived_rows']}",
        f"Unique fixtures: {report['unique_fixtures']}",
        f"Valid probability rows: {report['valid_probability_rows']}",
        f"Settled fixtures: {report['settled_fixtures']}",
        f"Valid settled predictions: {report['matched_valid_predictions']}",
        f"Missing results: {report['fixtures_missing_results']}",
        f"Malformed rows: {report['malformed_rows']}",
        f"Malformed result keys: {report['malformed_result_keys']}",
        f"Duplicate fixture groups: {report['duplicate_fixture_groups']}",
        f"Conflicting prediction groups: {report['conflicting_duplicate_groups']}",
        f"Ambiguous prediction fixtures excluded: {report['ambiguous_prediction_fixtures']}",
        f"Conflicting result groups: {report['conflicting_result_groups']}",
        f"Invalid result values: {report['invalid_result_values']}",
        f"Minimum review target: {report['minimum_sample_target']}",
        "",
        report["warning"],
    ]
    if report["status"] != "ready_for_review":
        lines.append(
            "No accuracy, calibration or profitability claim is supported."
        )
    return lines
