"""Audit whether archived Sports Machine forecasts support a real backtest.

This is a data-readiness check, not a prediction or performance claim.
"""
from collections import defaultdict
from math import isfinite

OUTCOMES = ("home", "draw", "away")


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

    fixtures = defaultdict(list)
    malformed = 0
    valid_probability_rows = 0
    settled_fixture_count = 0
    matched_valid_predictions = 0
    missing_results = 0
    invalid_result_values = 0

    for row in rows:
        if not isinstance(row, dict):
            malformed += 1
            continue
        date, home, away = (
            row.get("match_date"), row.get("home"), row.get("away")
        )
        if not all(isinstance(value, str) and value.strip()
                   for value in (date, home, away)):
            malformed += 1
            continue
        key = (date.strip(), home.strip(), away.strip())
        valid_probs = _valid_probability_vector(row)
        valid_probability_rows += int(valid_probs)
        fixtures[key].append({
            "valid_probabilities": valid_probs,
            "model_version": str(row.get("model_version") or ""),
        })

    for key, records in fixtures.items():
        actual = results.get(key)
        if actual is None:
            missing_results += 1
            continue
        if actual not in OUTCOMES:
            invalid_result_values += 1
            continue
        settled_fixture_count += 1
        if any(record["valid_probabilities"] for record in records):
            matched_valid_predictions += 1

    duplicate_fixtures = {
        key: records for key, records in fixtures.items() if len(records) > 1
    }
    conflicting_probability_records = 0
    for records in duplicate_fixtures.values():
        # Identical fixture repeats must not inflate the backtest. Flag when
        # archived rows disagree on the model version or probability vector.
        signatures = set()
        for record in records:
            row_probabilities = tuple(
                str(next((row.get(field) for row in
                    ("home_prob", "draw_prob", "away_prob")
                    if row.get("match_date") == key[0]
                    and row.get("home") == key[1]
                    and row.get("away") == key[2]), None))
                for field in ("home_prob", "draw_prob", "away_prob")
            )
            signatures.add((record["model_version"], row_probabilities))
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
        "unique_fixtures": total_fixtures,
        "duplicate_fixture_groups": len(duplicate_fixtures),
        "conflicting_duplicate_groups": conflicting_probability_records,
        "valid_probability_rows": valid_probability_rows,
        "settled_fixtures": settled_fixture_count,
        "matched_valid_predictions": matched_valid_predictions,
        "fixtures_missing_results": missing_results,
        "invalid_result_values": invalid_result_values,
        "minimum_sample_target": 100,
        "warning": (
            "This audit checks coverage only. Before evaluating performance, "
            "deduplicate fixtures, preserve forecast timestamps, split "
            "chronologically, and compare against bookmaker probabilities."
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
        f"Duplicate fixture groups: {report['duplicate_fixture_groups']}",
        f"Conflicting duplicate groups: {report['conflicting_duplicate_groups']}",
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
