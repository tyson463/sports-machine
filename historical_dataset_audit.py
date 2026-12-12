"""Audit whether archived Sports Machine forecasts support a real backtest.

This is a data-readiness check, not a prediction or performance claim.
"""
from collections import defaultdict
from datetime import date, datetime
from math import isfinite

OUTCOMES = ("home", "draw", "away")


def _normalise_fixture_part(value):
    if not isinstance(value, str) or not value.strip():
        return None
    return " ".join(value.split()).casefold()


def _normalise_fixture_key(key):
    if not isinstance(key, (tuple, list)) or len(key) != 3:
        return None
    date_value, home, away = key
    parts = (
        _normalise_fixture_part(date_value),
        _normalise_fixture_part(home),
        _normalise_fixture_part(away),
    )
    return parts if all(parts) else None


def _valid_probability_vector(row):
    values = []
    for key in ("home_prob", "draw_prob", "away_prob"):
        try:
            number = float(row.get(key))
        except (TypeError, ValueError):
            return False
        if not isfinite(number) or number < 0 or number > 1:
            return False
        values.append(number)
    return abs(sum(values) - 1.0) <= 0.02


def _forecast_timing(row, match_date):
    """Classify only what date-level archive metadata can prove.

    Same-day forecasts cannot be verified as pre-kickoff without a kickoff
    timestamp, so they are deliberately not counted as verified pre-match.
    """
    raw = row.get("picked_at")
    if not isinstance(raw, str) or not raw.strip():
        return "missing"
    try:
        value = raw.strip()
        if value.upper().endswith(" UTC"):
            value = value[:-4] + "+00:00"
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        forecast_day = parsed.date()
    except ValueError:
        return "invalid"
    try:
        fixture_day = date.fromisoformat(str(match_date))
    except ValueError:
        return "invalid"
    if forecast_day < fixture_day:
        return "pre_match_date_verified"
    if forecast_day == fixture_day:
        return "same_day_timing_unverified"
    return "after_match_date"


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
    timing_counts = defaultdict(int)

    for row in rows:
        if not isinstance(row, dict):
            malformed += 1
            continue
        date_value, home, away = (
            row.get("match_date"), row.get("home"), row.get("away")
        )
        key = _normalise_fixture_key((date_value, home, away))
        if key is None:
            malformed += 1
            continue
        valid_probs = _valid_probability_vector(row)
        valid_probability_rows += int(valid_probs)
        timing = _forecast_timing(row, date_value)
        timing_counts[timing] += 1
        fixtures[key].append({
            "valid_probabilities": valid_probs,
            "timing": timing,
            "model_version": str(row.get("model_version") or ""),
            "probability_vector": tuple(
                str(row.get(field)) for field in
                ("home_prob", "draw_prob", "away_prob")
            ),
        })

    settled_fixture_count = 0
    matched_valid_predictions = 0
    verified_pre_match_predictions = 0
    same_day_unverified_settled = 0
    post_match_forecasts_settled = 0
    missing_or_invalid_timing_settled = 0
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
        has_invalid = any(
            str(value).startswith("__INVALID__:")
            for value in observed_results
        )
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
        valid_records = [
            record for record in records if record["valid_probabilities"]
        ]
        if not valid_records:
            continue
        matched_valid_predictions += 1
        timings = {record["timing"] for record in valid_records}
        if "pre_match_date_verified" in timings:
            verified_pre_match_predictions += 1
        elif "same_day_timing_unverified" in timings:
            same_day_unverified_settled += 1
        elif "after_match_date" in timings:
            post_match_forecasts_settled += 1
        else:
            missing_or_invalid_timing_settled += 1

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

    return {
        "status": (
            "ready_for_review" if verified_pre_match_predictions >= 100
            else "insufficient_historical_data"
        ),
        "archived_rows": len(rows),
        "malformed_rows": malformed,
        "malformed_result_keys": malformed_result_keys,
        "unique_fixtures": len(fixtures),
        "duplicate_fixture_groups": len(duplicate_fixtures),
        "conflicting_duplicate_groups": conflicting_probability_records,
        "ambiguous_prediction_fixtures": ambiguous_prediction_fixtures,
        "valid_probability_rows": valid_probability_rows,
        "forecast_timing_counts": dict(timing_counts),
        "settled_fixtures": settled_fixture_count,
        "matched_valid_predictions": matched_valid_predictions,
        "verified_pre_match_predictions": verified_pre_match_predictions,
        "same_day_timing_unverified_settled": same_day_unverified_settled,
        "post_match_forecasts_settled": post_match_forecasts_settled,
        "missing_or_invalid_timing_settled": missing_or_invalid_timing_settled,
        "fixtures_missing_results": missing_results,
        "invalid_result_values": invalid_result_values,
        "conflicting_result_groups": conflicting_result_groups,
        "minimum_sample_target": 100,
        "warning": (
            "This audit checks coverage only. Date-only archives cannot prove "
            "that a same-day forecast preceded kickoff. A valid backtest needs "
            "kickoff timestamps, forecast timestamps, chronological holdouts, "
            "fixture deduplication and bookmaker baselines."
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
        f"Matched valid predictions: {report['matched_valid_predictions']}",
        f"Verified pre-match predictions: {report['verified_pre_match_predictions']}",
        f"Same-day timing unverified: {report['same_day_timing_unverified_settled']}",
        f"Post-match forecasts excluded: {report['post_match_forecasts_settled']}",
        f"Missing/invalid timing: {report['missing_or_invalid_timing_settled']}",
        f"Forecast timestamp counts: {report['forecast_timing_counts']}",
        f"Missing results: {report['fixtures_missing_results']}",
        f"Malformed rows: {report['malformed_rows']}",
        f"Malformed result keys: {report['malformed_result_keys']}",
        f"Duplicate fixture groups: {report['duplicate_fixture_groups']}",
        f"Conflicting prediction groups: {report['conflicting_duplicate_groups']}",
        f"Ambiguous prediction fixtures excluded: {report['ambiguous_prediction_fixtures']}",
        f"Conflicting result groups: {report['conflicting_result_groups']}",
        f"Invalid result values: {report['invalid_result_values']}",
        f"Minimum verified sample target: {report['minimum_sample_target']}",
        "",
        report["warning"],
    ]
    if report["status"] != "ready_for_review":
        lines.append(
            "No accuracy, calibration or profitability claim is supported."
        )
    return lines
