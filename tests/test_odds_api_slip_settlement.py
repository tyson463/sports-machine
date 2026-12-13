import sqlite3

from slip_result_ledger import record_proposed_slip, get_slip_settlement
from odds_api_slip_settlement import settle_from_odds_api_feed


MAPPING = {
    "competition_id": "nba",
    "sport": "basketball",
    "provider_sport_key": "basketball_nba",
}


def _connection(*, market="moneyline", selection="Boston Celtics", point=None):
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    record_proposed_slip(
        connection,
        slip_id="odds-api-slip",
        source_snapshot_id="snapshot",
        generated_at="2026-12-13T12:00:00Z",
        slip={"legs": [{
            "event_id": "event-123",
            "sport": "basketball",
            "competition": "NBA",
            "kickoff": "2026-12-13T20:00:00Z",
            "market": market,
            "selection": selection,
            "point": point,
            "odds": 1.80,
            "participant_a": "Boston Celtics",
            "participant_b": "New York Knicks",
        }]},
    )
    return connection


def _feed(*, home_score="110", away_score="101"):
    return {
        "provider": "the_odds_api",
        "sport_key": "basketball_nba",
        "source_url": "https://api.the-odds-api.com/v4/sports/basketball_nba/scores/",
        "fetched_at": "2026-12-14T01:00:00Z",
        "events": [{
            "id": "event-123",
            "sport_key": "basketball_nba",
            "commence_time": "2026-12-13T20:00:00Z",
            "home_team": "Boston Celtics",
            "away_team": "New York Knicks",
            "completed": True,
            "scores": [
                {"name": "Boston Celtics", "score": home_score},
                {"name": "New York Knicks", "score": away_score},
            ],
        }],
    }


def test_odds_api_adapter_settles_exact_mapped_event():
    connection = _connection()
    try:
        report = settle_from_odds_api_feed(connection, _feed(), mapping=MAPPING)
        assert report["observations_recorded"] == 1
        assert get_slip_settlement(connection, "odds-api-slip")["status"] == "WON"
    finally:
        connection.close()


def test_odds_api_adapter_rejects_competition_or_sport_mismatch():
    connection = _connection()
    try:
        wrong = dict(MAPPING, competition_id="atp_tour")
        report = None
        try:
            settle_from_odds_api_feed(connection, _feed(), mapping=wrong)
            assert False, "expected competition/sport mismatch"
        except ValueError as error:
            assert "registered sport" in str(error)
        wrong = dict(MAPPING, provider_sport_key="basketball_wnba")
        try:
            settle_from_odds_api_feed(connection, _feed(), mapping=wrong)
            assert False, "expected feed mapping mismatch"
        except ValueError as error:
            assert "sport key" in str(error)
    finally:
        connection.close()


def test_odds_api_adapter_requires_exact_mapped_source_url():
    connection = _connection()
    try:
        feed = _feed()
        feed["source_url"] = "https://example.invalid/fake"
        try:
            settle_from_odds_api_feed(connection, feed, mapping=MAPPING)
            assert False, "expected source URL validation"
        except ValueError as error:
            assert "exact" in str(error)
    finally:
        connection.close()


def test_odds_api_adapter_quarantines_ambiguous_event_matches():
    connection = _connection()
    try:
        feed = _feed()
        feed["events"].append(dict(feed["events"][0], id="event-duplicate"))
        report = settle_from_odds_api_feed(connection, feed, mapping=MAPPING)
        assert report["ambiguous"] == 1
        assert get_slip_settlement(connection, "odds-api-slip")["status"] == "PENDING"
    finally:
        connection.close()


def test_odds_api_adapter_does_not_guess_tied_two_way_moneyline():
    connection = _connection()
    try:
        report = settle_from_odds_api_feed(
            connection, _feed(home_score="100", away_score="100"), mapping=MAPPING
        )
        assert report["review_required"] == 1
        assert get_slip_settlement(connection, "odds-api-slip")["status"] == "PENDING"
    finally:
        connection.close()


def test_odds_api_adapter_records_push_as_void_review():
    connection = _connection(market="game_totals", selection="Over", point=211.0)
    try:
        report = settle_from_odds_api_feed(
            connection, _feed(home_score="105", away_score="106"), mapping=MAPPING
        )
        assert report["observations_recorded"] == 1
        assert get_slip_settlement(connection, "odds-api-slip")["status"] == "VOID_REVIEW"
    finally:
        connection.close()


def test_odds_api_adapter_does_not_settle_if_event_id_and_names_disagree():
    connection = _connection()
    try:
        feed = _feed()
        feed["events"][0]["home_team"] = "Unrelated Team"
        feed["events"][0]["scores"][0]["name"] = "Unrelated Team"
        report = settle_from_odds_api_feed(connection, feed, mapping=MAPPING)
        assert report["unmatched"] == 1
        assert get_slip_settlement(connection, "odds-api-slip")["status"] == "PENDING"
    finally:
        connection.close()
