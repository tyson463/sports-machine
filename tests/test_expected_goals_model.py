from datetime import datetime, timedelta, timezone

from expected_goals_model import estimate_expected_goals, estimate_fixture_market_snapshot


def history():
    rows = []
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for i in range(6):
        rows.extend([
            {"date": start + timedelta(days=i), "home_team": "A", "away_team": "B", "home_goals": 2, "away_goals": 0},
            {"date": start + timedelta(days=i), "home_team": "B", "away_team": "A", "home_goals": 1, "away_goals": 1},
            {"date": start + timedelta(days=i), "home_team": "C", "away_team": "A", "home_goals": 1, "away_goals": 0},
            {"date": start + timedelta(days=i), "home_team": "B", "away_team": "C", "home_goals": 2, "away_goals": 1},
        ])
    return rows


def test_estimator_returns_finite_rates_from_pre_kickoff_history():
    result = estimate_expected_goals(
        history(), "A", "B", datetime(2026, 2, 1, tzinfo=timezone.utc)
    )
    assert result["status"] == "experimental_unvalidated"
    assert 0 < result["home_expected_goals"] <= 8
    assert 0 < result["away_expected_goals"] <= 8
    assert result["sample_size"] == 24


def test_future_matches_are_excluded_from_training_sample():
    rows = history()
    rows.append({
        "date": datetime(2027, 1, 1, tzinfo=timezone.utc),
        "home_team": "A", "away_team": "B",
        "home_goals": 99, "away_goals": 0,
    })
    result = estimate_expected_goals(
        rows, "A", "B", datetime(2026, 2, 1, tzinfo=timezone.utc)
    )
    assert result["sample_size"] == 24


def test_insufficient_venue_history_fails_closed():
    result = estimate_expected_goals(
        history()[:2], "A", "B", datetime(2026, 2, 1, tzinfo=timezone.utc)
    )
    assert result["status"] == "insufficient_data"


def test_invalid_teams_and_cutoff_are_rejected():
    import pytest
    with pytest.raises(ValueError):
        estimate_expected_goals(history(), "A", "A", "2026-02-01")
    with pytest.raises(ValueError):
        estimate_expected_goals(history(), "A", "B", "not-a-date")


def test_bad_rows_and_negative_scores_are_ignored():
    rows = history() + [{
        "date": datetime(2026, 1, 8, tzinfo=timezone.utc),
        "home_team": "A", "away_team": "B",
        "home_goals": -1, "away_goals": 0,
    }]
    result = estimate_expected_goals(
        rows, "A", "B", datetime(2026, 2, 1, tzinfo=timezone.utc)
    )
    assert result["sample_size"] == 24



def test_fixture_snapshot_connects_goal_rates_to_coherent_markets():
    result = estimate_fixture_market_snapshot(
        history(), "A", "B", "2026-02-01T00:00:00Z"
    )
    assert result["status"] == "experimental_unvalidated"
    assert result["selection_eligible"] is False
    assert sum(result["markets"]["markets"]["1x2"].values()) == pytest.approx(1.0)
    assert result["warning"]
