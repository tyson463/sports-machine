from datetime import datetime, timedelta, timezone

from independent_prediction_validation import (
    _paired_bootstrap_ci, evaluate_walk_forward, evaluate_football_totals_walk_forward,
    evaluate_football_totals_walk_forward_many,
)
from independent_sports_predictor import (
    _deduplicate_results, _time, predict_event, predict_football_total_goals,
)


def _rows(sport="basketball", competition="nba", count=28):
    rows = []
    for index in range(count):
        rows.append({
            "event_id": f"game-{index}", "sport": sport,
            "competition_id": competition,
            "start_time": f"2026-11-{index + 1:02d}T12:00:00Z",
            "participant_a": "A", "participant_b": "B",
            "score_a": 110 if index % 2 else 95,
            "score_b": 95 if index % 2 else 110,
        })
    return rows


def test_walk_forward_uses_only_prior_events_and_no_odds():
    report = evaluate_walk_forward(_rows(), min_team_matches=1, min_competition_results=20)
    assert report["status"] == "completed"
    assert report["method"] == "strict_chronological_walk_forward"
    assert report["odds_used"] is False
    assert report["by_sport"]["basketball"]["model"]["samples"] > 0
    assert report["by_sport"]["basketball"]["outcome_classes"] == ["participant_a", "participant_b"]


def test_walk_forward_excludes_ties_for_no_draw_sports():
    rows = _rows()
    rows[-1] = dict(rows[-1], score_a=100, score_b=100)
    report = evaluate_walk_forward(rows, min_team_matches=1, min_competition_results=20)
    assert report["skipped"]["tie_in_no_draw_sport"] == 1


def test_walk_forward_scores_football_as_three_way():
    rows = _rows("football", "eng_premier_league")
    rows[2] = dict(rows[2], score_a=1, score_b=1)
    report = evaluate_walk_forward(rows, min_team_matches=1, min_competition_results=20)
    assert report["by_sport"]["football"]["outcome_classes"] == [
        "participant_a", "draw", "participant_b"
    ]



def _football_rows(count=32):
    start = datetime(2026, 10, 1, tzinfo=timezone.utc)
    rows = []
    for index in range(count):
        score_a, score_b = ((2, 1) if index % 3 else (0, 1))
        rows.append({
            "event_id": f"football-{index}", "sport": "football",
            "competition_id": "eng_premier_league",
            "start_time": (start + timedelta(days=index)).isoformat(),
            "participant_a": "Home FC", "participant_b": "Away FC",
            "score_a": score_a, "score_b": score_b,
        })
    return rows


def test_football_totals_prediction_is_odds_independent():
    rows = _football_rows()
    event = {
        "event_id": "future-football", "sport": "football",
        "competition_id": "eng_premier_league",
        "start_time": "2026-11-10T12:00:00Z",
        "participant_a": "Home FC", "participant_b": "Away FC",
    }
    first = predict_football_total_goals(event, rows, line=2.5)
    changed = predict_football_total_goals(
        event, [dict(row, odds=1.01, bookmaker="Book X") for row in rows], line=2.5
    )
    assert first["status"] == "prediction_available"
    assert first["probabilities"] == changed["probabilities"]
    assert abs(first["probabilities"]["over"] + first["probabilities"]["under"] - 1.0) < 1e-6
    assert first["probabilities"]["push"] == 0.0


def test_football_totals_walk_forward_compares_with_base_rate():
    report = evaluate_football_totals_walk_forward(
        _football_rows(), line=2.5, min_team_matches=5, min_competition_results=20
    )
    assert report["status"] == "completed"
    assert report["odds_used"] is False
    assert report["model_version"] == "football_poisson_totals_v1"
    assert report["model"]["samples"] > 0
    assert report["historical_base_rate_baseline"]["samples"] == report["model"]["samples"]



def test_walk_forward_does_not_use_same_kickoff_results():
    rows = _rows(count=28)
    same_kickoff = "2026-12-01T12:00:00Z"
    rows[26] = dict(rows[26], start_time=same_kickoff)
    rows[27] = dict(rows[27], start_time=same_kickoff)
    report = evaluate_walk_forward(
        rows, min_team_matches=1, min_competition_results=27
    )
    # Only 26 earlier unique fixtures exist before the shared kickoff.
    assert report["by_sport"] == {}
    assert report["skipped"]["insufficient_prior_history"] >= 2


def test_football_totals_walk_forward_covers_multiple_half_goal_lines():
    rows = _football_rows()
    reports = {
        line: evaluate_football_totals_walk_forward(
            rows, line=line, min_team_matches=1, min_competition_results=20
        )
        for line in (0.5, 1.5, 2.5, 3.5, 4.5)
    }
    assert set(reports) == {0.5, 1.5, 2.5, 3.5, 4.5}
    assert all(report["model"]["samples"] > 0 for report in reports.values())
    assert all(report["odds_used"] is False for report in reports.values())
    assert len({report["model"]["samples"] for report in reports.values()}) == 1
    assert len({report["model"]["log_loss"] for report in reports.values()}) > 1



def test_paired_bootstrap_confidence_interval_is_deterministic_and_paired():
    improvements = [0.1] * 40
    first = _paired_bootstrap_ci(improvements, replicates=200)
    second = _paired_bootstrap_ci(improvements, replicates=200)
    assert first == second
    assert first["samples"] == 40
    assert first["lower"] == 0.1
    assert first["upper"] == 0.1


def test_walk_forward_reports_paired_confidence_intervals():
    report = evaluate_walk_forward(_rows(), min_team_matches=1, min_competition_results=20)
    metrics = report["by_sport"]["basketball"]
    interval = metrics["paired_log_loss_improvement_95ci"]
    assert interval["method"] == "paired_bootstrap_percentile"
    assert interval["samples"] == metrics["model"]["samples"]
    assert interval["lower"] <= interval["mean"] <= interval["upper"]


def test_totals_walk_forward_reports_paired_confidence_intervals():
    report = evaluate_football_totals_walk_forward(
        _football_rows(), line=2.5, min_team_matches=1, min_competition_results=20
    )
    interval = report["paired_log_loss_improvement_95ci"]
    assert interval["method"] == "paired_bootstrap_percentile"
    assert interval["samples"] == report["model"]["samples"]
    assert interval["lower"] <= interval["mean"] <= interval["upper"]


def test_multi_line_totals_reuses_chronological_preparation_and_matches_single_line():
    import independent_prediction_validation as validation

    rows = _football_rows()
    lines = (0.5, 1.5, 2.5, 3.5, 4.5)
    original_index = validation._index_prior_results
    calls = []

    def counted_index(results):
        calls.append(len(results))
        return original_index(results)

    validation._index_prior_results = counted_index
    try:
        combined = evaluate_football_totals_walk_forward_many(
            rows, lines=lines, min_team_matches=1, min_competition_results=20
        )
    finally:
        validation._index_prior_results = original_index

    assert calls == [len(rows)]
    for line in lines:
        single = evaluate_football_totals_walk_forward(
            rows, line=line, min_team_matches=1, min_competition_results=20
        )
        assert combined[line] == single


def test_multi_line_totals_rejects_integer_lines():
    import pytest

    with pytest.raises(ValueError, match="half-goal line"):
        evaluate_football_totals_walk_forward_many(_football_rows(), lines=(0.5, 2.0))



def test_prepared_history_matches_raw_history_for_both_predictors():
    from datetime import datetime

    football = _football_rows()
    event = {
        "event_id": "future-football", "sport": "football",
        "competition_id": "eng_premier_league",
        "start_time": "2026-11-10T12:00:00Z",
        "participant_a": "Home FC", "participant_b": "Away FC",
    }
    kickoff = _time(event["start_time"])
    prepared = _deduplicate_results(football, kickoff)
    raw_totals = predict_football_total_goals(event, football, line=2.5)
    prepared_totals = predict_football_total_goals(
        event, football, line=2.5, prepared_history=prepared
    )
    assert prepared_totals == raw_totals

    basketball = _rows()
    elo_event = {
        "event_id": "future-game", "sport": "basketball", "competition_id": "nba",
        "start_time": "2026-12-20T12:00:00Z",
        "participant_a": "A", "participant_b": "B",
    }
    elo_history = _deduplicate_results(basketball, _time(elo_event["start_time"]))
    from independent_sports_predictor import predict_event
    assert predict_event(elo_event, basketball) == predict_event(
        elo_event, basketball, prepared_history=elo_history
    )

def test_incremental_prior_history_matches_cutoff_deduplication_with_conflicts():
    from collections import Counter, defaultdict
    import independent_prediction_validation as validation

    rows = [
        {
            "event_id": "one", "sport": "basketball", "competition_id": "nba",
            "start_time": "2026-01-01T12:00:00Z",
            "participant_a": "A", "participant_b": "B", "score_a": 100, "score_b": 90,
        },
        {
            "event_id": "one", "sport": "basketball", "competition_id": "nba",
            "start_time": "2026-01-01T12:00:00Z",
            "participant_a": "A", "participant_b": "B", "score_a": 100, "score_b": 90,
        },
        {
            "event_id": "two", "sport": "basketball", "competition_id": "nba",
            "start_time": "2026-01-02T12:00:00Z",
            "participant_a": "C", "participant_b": "D", "score_a": 80, "score_b": 75,
        },
        {
            "event_id": "two", "sport": "basketball", "competition_id": "nba",
            "start_time": "2026-01-03T12:00:00Z",
            "participant_a": "C", "participant_b": "D", "score_a": 70, "score_b": 75,
        },
    ]
    indexed = validation._index_prior_results(rows)
    cursors, accumulated, versions = Counter(), defaultdict(list), defaultdict(dict)

    before_conflict = _time("2026-01-02T18:00:00Z")
    incremental = validation._prior_rows_for_event(
        indexed, cursors, accumulated, versions, ("basketball", "nba"), before_conflict
    )
    assert incremental == _deduplicate_results(rows, before_conflict)
    assert [item[0] for item in incremental] == [
        _time("2026-01-01T12:00:00Z"), _time("2026-01-02T12:00:00Z")
    ]

    after_conflict = _time("2026-01-04T00:00:00Z")
    incremental = validation._prior_rows_for_event(
        indexed, cursors, accumulated, versions, ("basketball", "nba"), after_conflict
    )
    assert incremental == _deduplicate_results(rows, after_conflict)
    assert [item[1] for item in incremental] == ["A"]

def test_multi_line_totals_keeps_each_fixture_history_at_its_cutoff(monkeypatch):
    import independent_prediction_validation as validation

    rows = _football_rows(count=28)
    observed_history_sizes = []

    def fake_prediction(event, results, *, line, min_team_matches, min_competition_results, prepared_history):
        observed_history_sizes.append((line, event["event_id"], len(prepared_history)))
        return {
            "status": "prediction_available",
            "probabilities": {"over": 0.6, "under": 0.4},
        }

    monkeypatch.setattr(validation, "predict_football_total_goals", fake_prediction)
    reports = validation.evaluate_football_totals_walk_forward_many(
        rows, lines=(0.5, 1.5), min_team_matches=1, min_competition_results=20
    )

    assert set(reports) == {0.5, 1.5}
    assert observed_history_sizes[:8] == [
        (0.5, f"football-{index}", index) for index in range(20, 28)
    ]
    assert observed_history_sizes[8:] == [
        (1.5, f"football-{index}", index) for index in range(20, 28)
    ]


def test_walk_forward_measures_recent_form_signal_outcomes():
    rows = []
    start = datetime(2026, 10, 1, tzinfo=timezone.utc)
    # Establish a balanced historical baseline, then a losing run for A,
    # followed by a sustained turnaround for A.
    outcomes = ([True, False] * 10) + ([False] * 5) + ([True] * 12)
    for index, a_wins in enumerate(outcomes):
        rows.append({
            "event_id": f"signal-measure-{index}", "sport": "basketball",
            "competition_id": "nba",
            "start_time": (start + timedelta(days=index)).isoformat(),
            "participant_a": "A", "participant_b": "B",
            "score_a": 110 if a_wins else 95,
            "score_b": 95 if a_wins else 110,
        })

    report = evaluate_walk_forward(
        rows, min_team_matches=1, min_competition_results=20
    )
    signals = report["recent_form_signal_evaluation"]["basketball"]
    assert signals["form_improvement"]["samples"] > 0
    assert signals["recent_form_advantage"]["samples"] > 0
    assert signals["form_improvement"]["signal_side_model"]["samples"] == signals["form_improvement"]["samples"]
    assert signals["form_improvement"]["paired_log_loss_improvement_95ci"]["samples"] == signals["form_improvement"]["samples"]


def test_nhl_walk_forward_is_two_way_and_excludes_tied_final_scores():
    rows = _rows("ice_hockey", "nhl", count=30)
    rows[25] = dict(rows[25], score_a=3, score_b=3)
    report = evaluate_walk_forward(
        rows, min_team_matches=1, min_competition_results=20
    )
    metrics = report["by_sport"]["ice_hockey"]
    assert metrics["outcome_classes"] == ["participant_a", "participant_b"]
    assert metrics["model"]["samples"] > 0
    assert report["skipped"]["tie_in_no_draw_sport"] == 1
    assert report["odds_used"] is False
