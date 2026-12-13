import pytest

from sports_market_store import (
    connect,
    list_event_observations,
    list_market_quotes,
    record_event,
    record_market_quote,
)


def _event(observed_at="2026-12-08T16:00:00Z"):
    return {
        "event_id": "nba-game-1",
        "competition_id": "nba",
        "sport": "basketball",
        "start_time": "2026-12-09T19:00:00Z",
        "home_or_player_a": "Team A",
        "away_or_player_b": "Team B",
        "status": "scheduled",
        "provider": "test-feed",
        "source_observed_at": observed_at,
    }


def _quote(captured_at="2026-12-08T16:00:00Z", odds=1.91):
    return {
        "event_id": "nba-game-1",
        "competition_id": "nba",
        "sport": "basketball",
        "market": "spread",
        "selection": "Team A -3.5",
        "odds": odds,
        "provider": "test-feed",
        "captured_at": captured_at,
    }


def test_event_observations_are_append_only_and_exact_replays_are_ignored(tmp_path):
    connection = connect(tmp_path / "sports.sqlite3")
    try:
        first = record_event(connection, _event())
        replay = record_event(connection, _event())
        later = record_event(connection, _event("2026-12-08T16:05:00Z"))
        assert first["inserted"] is True
        assert replay["inserted"] is False
        assert later["inserted"] is True
        rows = list_event_observations(connection, "nba-game-1")
        assert len(rows) == 2
        assert rows[0]["observed_at"] > rows[1]["observed_at"]
    finally:
        connection.close()


def test_event_storage_requires_source_provenance(tmp_path):
    connection = connect(tmp_path / "sports.sqlite3")
    try:
        event = _event()
        event.pop("provider")
        with pytest.raises(ValueError, match="provider"):
            record_event(connection, event)
    finally:
        connection.close()


def test_market_quotes_preserve_price_history_and_dedupe_replays(tmp_path):
    connection = connect(tmp_path / "sports.sqlite3")
    try:
        first = record_market_quote(connection, _quote())
        replay = record_market_quote(connection, _quote())
        moved = record_market_quote(connection, _quote("2026-12-08T16:03:00Z", 1.85))
        assert first["inserted"] is True
        assert replay["inserted"] is False
        assert moved["inserted"] is True
        rows = list_market_quotes(connection, "nba-game-1", market="spread")
        assert len(rows) == 2
        assert rows[0]["odds"] == 1.85
        from sports_market_store import storage_report
        assert storage_report(connection)["storage_backend"] == "sqlite"
    finally:
        connection.close()


def test_market_store_rejects_invalid_quotes_and_limits(tmp_path):
    connection = connect(tmp_path / "sports.sqlite3")
    try:
        quote = _quote()
        quote["odds"] = 1
        with pytest.raises(ValueError, match="greater than 1"):
            record_market_quote(connection, quote)
        with pytest.raises(ValueError, match="limit"):
            list_market_quotes(connection, "nba-game-1", limit=0)
        with pytest.raises(ValueError, match="limit"):
            list_event_observations(connection, "nba-game-1", limit=True)
    finally:
        connection.close()


def test_market_quotes_keep_bookmaker_and_handicap_point_separate(tmp_path):
    connection = connect(tmp_path / "bookmaker-quotes.sqlite3")
    base = _quote()
    base.update({"bookmaker": "book-a", "point": -3.5})
    second = dict(base, bookmaker="book-b", odds=1.95)
    third = dict(base, bookmaker="book-a", point=-4.5, odds=1.87)
    try:
        first_result = record_market_quote(connection, base)
        second_result = record_market_quote(connection, second)
        third_result = record_market_quote(connection, third)
        replay_result = record_market_quote(connection, base)
        rows = list_market_quotes(connection, "nba-game-1", market="spread")
        assert first_result["inserted"] is True
        assert second_result["inserted"] is True
        assert third_result["inserted"] is True
        assert replay_result["inserted"] is False
        assert len(rows) == 3
        assert {row["bookmaker"] for row in rows} == {"book-a", "book-b"}
        assert {row["point"] for row in rows} == {"-3.5", "-4.5"}
    finally:
        connection.close()


def test_market_store_migrates_legacy_quote_table_without_losing_rows(tmp_path):
    import sqlite3

    path = tmp_path / "legacy.sqlite3"
    raw = sqlite3.connect(path)
    raw.execute("""
        CREATE TABLE sport_market_quotes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL,
            competition_id TEXT NOT NULL,
            sport TEXT NOT NULL,
            market TEXT NOT NULL,
            selection TEXT NOT NULL,
            odds REAL NOT NULL,
            provider TEXT NOT NULL,
            captured_at TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            UNIQUE(event_id, market, selection, provider, captured_at)
        )
    """)
    raw.execute("""
        INSERT INTO sport_market_quotes
        (event_id, competition_id, sport, market, selection, odds, provider,
         captured_at, payload_json)
        VALUES ('legacy-event', 'nba', 'basketball', 'moneyline', 'Team A',
                1.8, 'old-feed', '2026-12-08T16:00:00Z', '{}')
    """)
    raw.commit()
    raw.close()

    connection = connect(path)
    try:
        rows = list_market_quotes(connection, "legacy-event")
        assert len(rows) == 1
        columns = {
            row["name"] for row in connection.execute(
                "PRAGMA table_info(sport_market_quotes)"
            ).fetchall()
        }
        assert {"bookmaker", "point"}.issubset(columns)
        assert rows[0]["bookmaker"] == ""
        assert rows[0]["point"] == ""
    finally:
        connection.close()


def test_slip_snapshots_are_persisted_and_deduplicated(tmp_path):
    from sports_market_store import (
        get_slip_snapshot, list_slip_snapshots, record_slip_snapshot,
    )
    connection = connect(tmp_path / "slip-history.sqlite3")
    payload = {
        "generated_at": "2026-12-09T10:00:00Z",
        "status": "proposed",
        "filters": {"horizon_hours": 72},
        "slips": [{"slip_number": 1, "legs": [{"event_id": "event-a"}]}],
    }
    try:
        first = record_slip_snapshot(connection, payload)
        replay_payload = dict(payload, generated_at="2026-12-09T10:05:00Z")
        replay = record_slip_snapshot(connection, replay_payload)
        assert first["inserted"] is True
        assert replay["inserted"] is False
        assert first["snapshot_id"] == replay["snapshot_id"]
        rows = list_slip_snapshots(connection)
        assert len(rows) == 1
        assert get_slip_snapshot(connection, first["snapshot_id"])["payload"]["slips"] == payload["slips"]
        assert get_slip_snapshot(connection, "missing") is None
    finally:
        connection.close()


def test_slip_snapshot_rejects_invalid_payload_and_history_limit(tmp_path):
    from sports_market_store import list_slip_snapshots, record_slip_snapshot
    connection = connect(tmp_path / "slip-history-validation.sqlite3")
    try:
        with pytest.raises(ValueError, match="generated_at"):
            record_slip_snapshot(connection, {"slips": []})
        with pytest.raises(ValueError, match="limit"):
            list_slip_snapshots(connection, limit=0)
    finally:
        connection.close()


def test_market_quotes_can_omit_wide_payload_for_internal_aggregation(tmp_path):
    connection = connect(tmp_path / "lean-quotes.sqlite3")
    try:
        quote = _quote()
        quote["payload_json"] = {"provider_payload": "x" * 5000}
        record_market_quote(connection, quote)
        rows = list_market_quotes(
            connection, "nba-game-1", market="spread", include_payload=False
        )
        assert len(rows) == 1
        assert "odds" in rows[0]
        assert "captured_at" in rows[0]
        assert "payload_json" not in rows[0]
        full_rows = list_market_quotes(connection, "nba-game-1", market="spread")
        assert full_rows[0]["payload_json"]
    finally:
        connection.close()



def test_market_store_indexes_quotes_for_fresh_sport_scans(tmp_path):
    connection = connect(tmp_path / "quote-scan-index.sqlite3")
    try:
        indexes = {
            row["name"] for row in connection.execute(
                "PRAGMA index_list(sport_market_quotes)"
            ).fetchall()
        }
        assert "idx_sport_quotes_sport_captured_at" in indexes
    finally:
        connection.close()


def test_daily_slip_cap_prevents_repeated_fixtures_and_limits_total(tmp_path):
    from sports_market_store import apply_daily_slip_cap, record_slip_snapshot

    connection = connect(tmp_path / "daily-slip-cap.sqlite3")
    try:
        def slip(event_id):
            return {
                "legs": [{"event_id": event_id, "candidate_id": "candidate-" + event_id}],
                "status": "proposed",
            }

        first = {
            "generated_at": "2026-12-13T08:00:00+00:00",
            "date_utc": "2026-12-13",
            "slips": [slip("event-a")],
        }
        apply_daily_slip_cap(connection, first, target=3)
        assert connection.in_transaction is True
        record_slip_snapshot(connection, first)
        assert connection.in_transaction is False

        second = {
            "generated_at": "2026-12-13T08:15:00+00:00",
            "date_utc": "2026-12-13",
            "slips": [slip("event-a"), slip("event-b"), slip("event-c"), slip("event-d")],
        }
        apply_daily_slip_cap(connection, second, target=3)
        assert [item["legs"][0]["event_id"] for item in second["slips"]] == [
            "event-b", "event-c"
        ]
        assert second["daily_slate"]["generated_slips_today"] == 3
        assert second["daily_slate"]["remaining_generation_slots"] == 0
        assert second["daily_slate"]["generation_cap_reached"] is True

        record_slip_snapshot(connection, second)
        third = {
            "generated_at": "2026-12-13T08:30:00+00:00",
            "date_utc": "2026-12-13",
            "slips": [slip("event-e")],
        }
        apply_daily_slip_cap(connection, third, target=3)
        assert third["slips"] == []
        assert third["daily_slate"]["generation_cap_reached"] is True
    finally:
        connection.close()


def test_daily_slip_cap_validates_target_and_timestamp(tmp_path):
    from sports_market_store import apply_daily_slip_cap

    connection = connect(tmp_path / "daily-slip-cap-validation.sqlite3")
    try:
        with pytest.raises(ValueError, match="positive integer"):
            apply_daily_slip_cap(
                connection,
                {"generated_at": "2026-12-13T08:00:00+00:00", "slips": []},
                target=0,
            )
        with pytest.raises(ValueError, match="generated_at"):
            apply_daily_slip_cap(connection, {"slips": []})
    finally:
        connection.close()
