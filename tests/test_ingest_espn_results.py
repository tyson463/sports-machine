import sqlite3

import pytest

from ingest_espn_results import run_ingestion
from results_tracker import result_status


def test_manual_ingestion_persists_completed_score_and_timestamp(tmp_path):
    database = tmp_path / "results.sqlite3"
    calls = []

    def fake_fetcher(**kwargs):
        calls.append(kwargs)
        return {
            "provider": "espn",
            "sport_key": "soccer_epl",
            "fetched_at": "2026-12-12T22:00:00+00:00",
            "events": [{
                "completed": True,
                "commence_time": "2026-12-12T19:00:00Z",
                "home_team": "Arsenal",
                "away_team": "Chelsea",
                "scores": [
                    {"name": "Arsenal", "score": 2},
                    {"name": "Chelsea", "score": 1},
                ],
            }],
        }

    report = run_ingestion(
        sport_key="soccer_epl",
        db_path=database,
        days_from=2,
        now=None,
        fetcher=fake_fetcher,
    )

    assert calls == [{"sport_key": "soccer_epl", "days_from": 2, "now": None}]
    assert report["status"] == "completed"
    assert report["received"] == 1
    assert report["recorded"] == 1
    assert report["rejected"] == 0

    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    try:
        result = result_status(
            connection,
            match_date="2026-12-12",
            home="Arsenal",
            away="Chelsea",
        )
        row = connection.execute(
            "SELECT source, observed_at FROM result_observations"
        ).fetchone()
    finally:
        connection.close()

    assert result["status"] == "SINGLE_SOURCE"
    assert result["score"] == [2, 1]
    assert row["source"] == "espn:soccer_epl"
    assert row["observed_at"] == "2026-12-12T22:00:00+00:00"


def test_invalid_days_from_does_not_call_provider(tmp_path):
    called = False

    def fake_fetcher(**kwargs):
        nonlocal called
        called = True
        raise AssertionError("provider must not be called")

    with pytest.raises(ValueError, match="days_from"):
        run_ingestion(
            sport_key="soccer_epl",
            db_path=tmp_path / "results.sqlite3",
            days_from=4,
            fetcher=fake_fetcher,
        )
    assert called is False


def test_unknown_sport_key_is_rejected_by_adapter_before_database_write(tmp_path):
    def fake_fetcher(**kwargs):
        raise RuntimeError("unknown sport mapping")

    with pytest.raises(RuntimeError, match="unknown sport mapping"):
        run_ingestion(
            sport_key="not_a_real_sport",
            db_path=tmp_path / "results.sqlite3",
            fetcher=fake_fetcher,
        )
    assert not (tmp_path / "results.sqlite3").exists()


def test_mismatched_feed_identity_is_rejected_before_database_write(tmp_path):
    def fake_fetcher(**kwargs):
        return {
            "provider": "different_provider",
            "sport_key": "soccer_epl",
            "fetched_at": "2026-12-12T22:00:00Z",
            "events": [],
        }

    with pytest.raises(ValueError, match="does not match"):
        run_ingestion(
            sport_key="soccer_epl",
            db_path=tmp_path / "results.sqlite3",
            fetcher=fake_fetcher,
        )
    assert not (tmp_path / "results.sqlite3").exists()
