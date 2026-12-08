import sqlite3

import pytest

from results_tracker import record_result, result_status


def db():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    return connection


def record(connection, source, outcome="home", **kwargs):
    return record_result(
        connection,
        match_date="2026-12-01",
        home="Arsenal",
        away="Chelsea",
        outcome=outcome,
        source=source,
        observed_at="2026-12-01T20:00:00Z",
        **kwargs,
    )


def test_single_source_result_is_not_mislabelled_confirmed():
    connection = db()
    record(connection, "feed_a")
    result = result_status(
        connection, match_date="2026-12-01", home="Arsenal", away="Chelsea"
    )
    assert result["status"] == "SINGLE_SOURCE"
    assert result["outcome"] == "home"


def test_independent_sources_agree():
    connection = db()
    record(connection, "feed_a")
    record(connection, "feed_b")
    result = result_status(
        connection, match_date="2026-12-01", home="Arsenal", away="Chelsea"
    )
    assert result["status"] == "MULTI_SOURCE_AGREEMENT"
    assert result["sources"] == ["feed_a", "feed_b"]


def test_conflicting_sources_are_disputed():
    connection = db()
    record(connection, "feed_a", "home")
    record(connection, "feed_b", "draw")
    result = result_status(
        connection, match_date="2026-12-01", home="Arsenal", away="Chelsea"
    )
    assert result["status"] == "DISPUTED"
    assert result["outcome"] is None


def test_score_and_outcome_must_agree():
    connection = db()
    with pytest.raises(ValueError):
        record(connection, "feed_a", outcome="home", home_goals=0, away_goals=2)


def test_naive_observation_time_is_rejected():
    connection = db()
    with pytest.raises(ValueError):
        record_result(
            connection,
            match_date="2026-12-01",
            home="Arsenal",
            away="Chelsea",
            outcome="home",
            source="feed_a",
            observed_at="2026-12-01T20:00:00",
        )


def test_missing_result_is_pending():
    result = result_status(
        db(), match_date="2026-12-01", home="Arsenal", away="Chelsea"
    )
    assert result["status"] == "PENDING"
