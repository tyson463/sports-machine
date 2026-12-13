import sqlite3

from slip_result_ledger import record_proposed_slip, get_slip_settlement
from espn_slip_settlement import settle_from_espn_feed


def _connection():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    record_proposed_slip(
        connection,
        slip_id="nba-slip",
        source_snapshot_id="snapshot",
        generated_at="2026-12-13T12:00:00Z",
        slip={"legs": [{
            "event_id": "odds-api-event-1",
            "sport": "basketball",
            "competition": "NBA",
            "kickoff": "2026-12-13T20:00:00Z",
            "market": "moneyline",
            "selection": "Boston Celtics",
            "odds": 1.70,
            "participant_a": "Boston Celtics",
            "participant_b": "New York Knicks",
        }]},
    )
    return connection


def _feed():
    return {
        "provider": "espn",
        "sport_key": "basketball_nba",
        "source_url": "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard",
        "fetched_at": "2026-12-14T01:00:00Z",
        "events": [{
            "id": "401-event",
            "home_team": "Boston Celtics",
            "away_team": "New York Knicks",
            "commence_time": "2026-12-13T20:00:00Z",
            "completed": True,
            "scores": [{"name": "Boston Celtics", "score": 110},
                       {"name": "New York Knicks", "score": 101}],
        }],
    }


def test_espn_adapter_records_winner_for_exactly_matched_completed_event():
    connection = _connection()
    try:
        report = settle_from_espn_feed(connection, _feed())
        assert report["observations_recorded"] == 1
        status = get_slip_settlement(connection, "nba-slip")
        assert status["status"] == "WON"
    finally:
        connection.close()


def test_espn_adapter_records_lost_leg_when_selected_team_loses():
    connection = _connection()
    try:
        feed = _feed()
        feed["events"][0]["scores"] = [
            {"name": "Boston Celtics", "score": 99},
            {"name": "New York Knicks", "score": 105},
        ]
        report = settle_from_espn_feed(connection, feed)
        assert report["observations_recorded"] == 1
        assert get_slip_settlement(connection, "nba-slip")["status"] == "LOST"
    finally:
        connection.close()


def test_espn_adapter_does_not_settle_ambiguous_duplicate_events():
    connection = _connection()
    try:
        feed = _feed()
        duplicate = dict(feed["events"][0], id="402-event")
        feed["events"].append(duplicate)
        report = settle_from_espn_feed(connection, feed)
        assert report["ambiguous"] == 1
        assert get_slip_settlement(connection, "nba-slip")["status"] == "PENDING"
    finally:
        connection.close()


def test_espn_adapter_skips_incomplete_events_and_unsupported_markets():
    connection = _connection()
    try:
        feed = _feed()
        feed["events"][0]["completed"] = False
        report = settle_from_espn_feed(connection, feed)
        assert report["unmatched"] == 1
        assert get_slip_settlement(connection, "nba-slip")["status"] == "PENDING"
    finally:
        connection.close()


def test_espn_adapter_rejects_non_espn_or_missing_source_url():
    connection = _connection()
    try:
        feed = _feed()
        feed["provider"] = "unknown"
        try:
            settle_from_espn_feed(connection, feed)
            assert False, "expected provider validation"
        except ValueError as error:
            assert "ESPN" in str(error)
        feed = _feed()
        feed.pop("source_url")
        try:
            settle_from_espn_feed(connection, feed)
            assert False, "expected source URL validation"
        except ValueError as error:
            assert "HTTPS" in str(error)
    finally:
        connection.close()
