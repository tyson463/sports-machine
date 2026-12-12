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
    result = result_status(connection, match_date="2026-12-01", home="Arsenal", away="Chelsea")
    assert result["status"] == "SINGLE_SOURCE"
    assert result["outcome"] == "home"


def test_independent_sources_agree():
    connection = db()
    record(connection, "feed_a")
    record(connection, "feed_b")
    result = result_status(connection, match_date="2026-12-01", home="Arsenal", away="Chelsea")
    assert result["status"] == "MULTI_SOURCE_AGREEMENT"
    assert result["sources"] == ["feed_a", "feed_b"]


def test_conflicting_sources_are_disputed():
    connection = db()
    record(connection, "feed_a", "home")
    record(connection, "feed_b", "draw")
    result = result_status(connection, match_date="2026-12-01", home="Arsenal", away="Chelsea")
    assert result["status"] == "DISPUTED"
    assert result["outcome"] is None


def test_score_and_outcome_must_agree():
    with pytest.raises(ValueError):
        record(db(), "feed_a", outcome="home", home_goals=0, away_goals=2)


def test_naive_observation_time_is_rejected():
    with pytest.raises(ValueError):
        record_result(
            db(), match_date="2026-12-01", home="Arsenal", away="Chelsea",
            outcome="home", source="feed_a", observed_at="2026-12-01T20:00:00",
        )


def test_missing_result_is_pending():
    result = result_status(db(), match_date="2026-12-01", home="Arsenal", away="Chelsea")
    assert result["status"] == "PENDING"


def test_tracker_matches_case_accent_and_punctuation_variants():
    connection = db()
    record_result(
        connection, match_date="01/12/2026", home="Atlético  Madrid",
        away="Real-Madrid", outcome="home", source="feed_a",
        observed_at="2026-12-01T20:00:00Z",
    )
    result = result_status(
        connection, match_date="2026-12-01", home="ATLETICO MADRID",
        away="Real Madrid",
    )
    assert result["status"] == "SINGLE_SOURCE"
    assert result["outcome"] == "home"


def test_different_exact_scores_from_sources_are_disputed_even_if_outcome_matches():
    connection = db()
    record(connection, "feed_a", "home", home_goals=2, away_goals=0)
    record(connection, "feed_b", "home", home_goals=3, away_goals=0)
    result = result_status(connection, match_date="2026-12-01", home="Arsenal", away="Chelsea")
    assert result["status"] == "DISPUTED"
    assert result["outcome"] is None
    assert result["score"] is None


def test_agreed_exact_score_is_returned():
    connection = db()
    record(connection, "feed_a", "home", home_goals=2, away_goals=0)
    record(connection, "feed_b", "home", home_goals=2, away_goals=0)
    result = result_status(connection, match_date="2026-12-01", home="Arsenal", away="Chelsea")
    assert result["status"] == "MULTI_SOURCE_AGREEMENT"
    assert result["score"] == [2, 0]


def test_ingest_score_feed_records_completed_scores_and_skips_live_events():
    from results_tracker import ingest_score_feed

    connection = db()
    feed = {
        "provider": "espn",
        "sport_key": "soccer_epl",
        "fetched_at": "2026-12-01T22:00:00Z",
        "events": [
            {
                "completed": True,
                "commence_time": "2026-12-01T19:00:00Z",
                "home_team": "Arsenal",
                "away_team": "Chelsea",
                "scores": [
                    {"name": "Arsenal", "score": "2"},
                    {"name": "Chelsea", "score": "0"},
                ],
            },
            {"completed": False, "scores": []},
        ],
    }
    counts = ingest_score_feed(connection, feed)
    assert counts == {
        "received": 2, "recorded": 1, "skipped_incomplete": 1, "rejected": 0
    }
    result = result_status(connection, match_date="2026-12-01", home="Arsenal", away="Chelsea")
    assert result["status"] == "SINGLE_SOURCE"
    assert result["score"] == [2, 0]


def test_ingest_rejects_naive_kickoff_timestamp():
    from results_tracker import ingest_score_feed

    with pytest.raises(ValueError):
        ingest_score_feed(db(), {
            "provider": "espn",
            "sport_key": "soccer_epl",
            "fetched_at": "2026-12-01T22:00:00Z",
            "events": [{
                "completed": True,
                "commence_time": "2026-12-01T19:00:00",
                "home_team": "Arsenal",
                "away_team": "Chelsea",
                "scores": [
                    {"name": "Arsenal", "score": "2"},
                    {"name": "Chelsea", "score": "0"},
                ],
            }],
        })
