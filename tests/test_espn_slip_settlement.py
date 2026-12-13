import sqlite3

from slip_result_ledger import record_proposed_slip, get_slip_settlement
from espn_slip_settlement import settle_from_espn_feed


def _connection(*, sport="basketball", competition="NBA", market="moneyline", selection="Boston Celtics", slip_id="nba-slip", participant_a="Boston Celtics", participant_b="New York Knicks"):
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    record_proposed_slip(
        connection,
        slip_id=slip_id,
        source_snapshot_id="snapshot",
        generated_at="2026-12-13T12:00:00Z",
        slip={"legs": [{
            "event_id": "odds-api-event-1",
            "sport": sport,
            "competition": competition,
            "kickoff": "2026-12-13T20:00:00Z",
            "market": market,
            "selection": selection,
            "odds": 1.70,
            "participant_a": participant_a,
            "participant_b": participant_b,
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



def test_espn_adapter_does_not_cross_settle_same_teams_from_other_competition():
    connection = _connection(competition="EuroLeague")
    try:
        report = settle_from_espn_feed(connection, _feed())
        assert report["unmatched"] == 0
        assert report["observations_recorded"] == 0
        assert get_slip_settlement(connection, "nba-slip")["status"] == "PENDING"
    finally:
        connection.close()


def _football_feed():
    return {
        "provider": "espn",
        "sport_key": "soccer_epl",
        "source_url": "https://site.api.espn.com/apis/site/v2/sports/soccer/eng.1/scoreboard",
        "fetched_at": "2026-12-14T01:00:00Z",
        "events": [{
            "id": "football-event",
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "commence_time": "2026-12-13T20:00:00Z",
            "completed": True,
            "scores": [{"name": "Arsenal", "score": 1},
                       {"name": "Chelsea", "score": 1}],
        }],
    }


def test_espn_adapter_settles_1x2_draw_as_won_for_draw_selection():
    connection = _connection(
        sport="football", competition="Premier League", market="1x2",
        selection="Draw", slip_id="football-draw",
        participant_a="Arsenal", participant_b="Chelsea",
    )
    try:
        report = settle_from_espn_feed(connection, _football_feed())
        assert report["observations_recorded"] == 1
        assert get_slip_settlement(connection, "football-draw")["status"] == "WON"
    finally:
        connection.close()


def test_espn_adapter_marks_draw_no_bet_tie_void_for_review():
    connection = _connection(
        sport="football", competition="Premier League", market="draw_no_bet",
        selection="Arsenal", slip_id="football-dnb",
        participant_a="Arsenal", participant_b="Chelsea",
    )
    try:
        report = settle_from_espn_feed(connection, _football_feed())
        assert report["observations_recorded"] == 1
        assert get_slip_settlement(connection, "football-dnb")["status"] == "VOID_REVIEW"
    finally:
        connection.close()


def test_espn_adapter_rejects_unmapped_or_wrong_scoreboard_url():
    connection = _connection()
    try:
        feed = _feed()
        feed["source_url"] = "https://attacker.example/fake-scoreboard"
        try:
            settle_from_espn_feed(connection, feed)
            assert False, "expected mapped ESPN URL validation"
        except ValueError as error:
            assert "mapped HTTPS" in str(error)
    finally:
        connection.close()


def test_every_espn_feed_key_has_a_competition_identity():
    from espn_score_api import ESPN_LEAGUES
    from espn_slip_settlement import ESPN_COMPETITIONS
    assert set(ESPN_LEAGUES) == set(ESPN_COMPETITIONS)


def test_espn_adapter_quarantines_soccer_final_after_extra_time():
    connection = _connection(
        sport="football", competition="Premier League", market="1x2",
        selection="Draw", slip_id="football-aet",
        participant_a="Arsenal", participant_b="Chelsea",
    )
    try:
        feed = _football_feed()
        feed["events"][0]["status_detail"] = "Final/After Extra Time"
        report = settle_from_espn_feed(connection, feed)
        assert report["unsupported_sport_event"] == 1
        assert get_slip_settlement(connection, "football-aet")["status"] == "PENDING"
    finally:
        connection.close()


def test_espn_competition_map_includes_mlb_and_wnba():
    from espn_slip_settlement import ESPN_COMPETITIONS
    assert ESPN_COMPETITIONS["baseball_mlb"] == "mlb"
    assert ESPN_COMPETITIONS["basketball_wnba"] == "wnba"
