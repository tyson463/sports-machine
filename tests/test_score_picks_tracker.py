import sqlite3

from results_tracker import record_result
from score_picks import load_results


def make_db(path):
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    return connection


def add_result(connection, *, source, outcome="home", score=(2, 0)):
    return record_result(
        connection,
        match_date="2026-12-12",
        home="Arsenal",
        away="Chelsea",
        outcome=outcome,
        source=source,
        observed_at="2026-12-12T22:00:00Z",
        home_goals=score[0],
        away_goals=score[1],
    )


def test_scorecard_loads_results_from_existing_tracker_database(tmp_path, monkeypatch):
    database = tmp_path / "sports_machine_results.sqlite3"
    connection = make_db(database)
    add_result(connection, source="espn:soccer_epl")
    connection.close()

    monkeypatch.delenv("SPORTS_MACHINE_RESULTS_DB", raising=False)
    monkeypatch.chdir(tmp_path)
    results = load_results()

    assert results[("2026-12-12", "arsenal", "chelsea")] == "home"


def test_scorecard_quarantines_disputed_tracker_results(tmp_path, monkeypatch):
    database = tmp_path / "results.sqlite3"
    connection = make_db(database)
    add_result(connection, source="feed_a", outcome="home", score=(2, 0))
    add_result(connection, source="feed_b", outcome="home", score=(3, 0))
    connection.close()

    monkeypatch.chdir(tmp_path)
    results = load_results()

    assert ("2026-12-12", "arsenal", "chelsea") not in results


def test_missing_tracker_database_is_not_created_by_report(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    results = load_results()

    assert results == {}
    assert not (tmp_path / "sports_machine_results.sqlite3").exists()


def test_explicit_tracker_database_path_is_supported(tmp_path):
    database = tmp_path / "custom.sqlite3"
    connection = make_db(database)
    add_result(connection, source="espn:soccer_epl")
    connection.close()

    results = load_results(tracker_db=str(database))

    assert results[("2026-12-12", "arsenal", "chelsea")] == "home"
