import pytest
from datetime import datetime, timezone

from sports_market_store import (
    connect,
    list_event_observations,
    list_market_quotes,
    record_event,
    record_market_quote,
    record_event_result,
    list_event_results,
    result_coverage_report,
    list_recent_event_observations,
    list_event_results_for_competitions,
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




def test_prediction_history_is_loaded_per_requested_competition(tmp_path):
    connection = connect(tmp_path / "scoped-prediction-history.sqlite3")
    try:
        def result(event_id, sport, competition, index):
            score_a, score_b = (2, 1) if index % 2 else (0, 1)
            return {
                "event_id": event_id,
                "competition_id": competition,
                "sport": sport,
                "provider": "results-feed",
                "provider_event_id": event_id,
                "start_time": f"2026-12-{(index % 28) + 1:02d}T12:00:00Z",
                "participant_a": f"{competition}-A",
                "participant_b": f"{competition}-B",
                "score_a": score_a,
                "score_b": score_b,
                "outcome": "a" if score_a > score_b else "b",
                "match_method": "canonical_event_id",
                "observed_at": f"2026-12-{(index % 28) + 1:02d}T13:00:00Z",
                "source_url": "https://example.test/result",
            }

        # A high-volume competition must not crowd a smaller requested league
        # out of the predictor's historical sample.
        for index in range(8):
            record_event_result(connection, result(f"nba-{index}", "basketball", "nba", index))
        for index in range(3):
            record_event_result(connection, result(f"atp-{index}", "tennis", "atp_tour", index))

        rows = list_event_results_for_competitions(
            connection, [("basketball", "nba"), ("tennis", "atp_tour")],
            limit_per_competition=3,
        )
        assert len(rows) == 6
        assert sum(row["competition_id"] == "nba" for row in rows) == 3
        assert sum(row["competition_id"] == "atp_tour" for row in rows) == 3
        assert {row["sport"] for row in rows} == {"basketball", "tennis"}
    finally:
        connection.close()


def test_prediction_history_scoping_validates_limit(tmp_path):
    connection = connect(tmp_path / "scoped-prediction-history-validation.sqlite3")
    try:
        with pytest.raises(ValueError, match="limit_per_competition"):
            list_event_results_for_competitions(
                connection, [("basketball", "nba")], limit_per_competition=0
            )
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
        def slip(*event_ids):
            return {
                "legs": [
                    {"event_id": event_id, "candidate_id": "candidate-" + event_id}
                    for event_id in event_ids
                ],
                "status": "proposed",
            }

        first = {
            "generated_at": "2026-12-13T08:00:00+00:00",
            "date_utc": "2026-12-13",
            "slips": [slip("event-a", "event-b")],
        }
        apply_daily_slip_cap(connection, first, target=3)
        assert connection.in_transaction is True
        record_slip_snapshot(connection, first)
        assert connection.in_transaction is False

        second = {
            "generated_at": "2026-12-13T08:15:00+00:00",
            "date_utc": "2026-12-13",
            "slips": [
                slip("event-b", "event-a"),
                slip("event-a", "event-c"),
                slip("event-c", "event-d"),
                slip("event-e", "event-f"),
            ],
        }
        apply_daily_slip_cap(connection, second, target=3)
        assert [
            [leg["event_id"] for leg in item["legs"]]
            for item in second["slips"]
        ] == [["event-a", "event-c"], ["event-c", "event-d"]]
        assert second["daily_slate"]["generated_slips_today"] == 3
        assert second["daily_slate"]["remaining_generation_slots"] == 0
        assert second["daily_slate"]["generation_cap_reached"] is True
        assert second["daily_slate"]["candidate_slips_before_daily_cap"] == 4
        assert second["daily_slate"]["accepted_new_slips"] == 2
        assert second["daily_slate"]["daily_cap_rejected_duplicate_signature_count"] == 1
        assert second["daily_slate"]["daily_cap_rejected_used_fixture_count"] == 0
        assert second["daily_slate"]["daily_cap_rejected_generation_limit_count"] == 1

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




def test_daily_slip_cap_ignores_rejected_or_legacy_snapshot_candidates(tmp_path):
    from sports_market_store import apply_daily_slip_cap, record_slip_snapshot

    connection = connect(tmp_path / "daily-slip-cap-legacy.sqlite3")
    try:
        # Simulate ten old snapshots that archived raw candidates even though
        # the daily cap accepted none of them.
        for index in range(10):
            record_slip_snapshot(connection, {
                "generated_at": f"2026-12-13T0{index}:00:00+00:00",
                "date_utc": "2026-12-13",
                "slips": [{
                    "legs": [
                        {"event_id": f"rejected-{index}-a"},
                        {"event_id": f"rejected-{index}-b"},
                    ],
                }],
                "daily_slate": {
                    "candidate_slips_before_daily_cap": 1,
                    "accepted_new_slips": 0,
                    "daily_cap_rejected_count": 1,
                },
            })

        candidate = {
            "generated_at": "2026-12-13T11:00:00+00:00",
            "date_utc": "2026-12-13",
            "slips": [{
                "legs": [
                    {"event_id": "new-event-a"},
                    {"event_id": "new-event-b"},
                ],
            }],
        }
        apply_daily_slip_cap(connection, candidate, target=10)

        assert len(candidate["slips"]) == 1
        assert candidate["daily_slate"]["accepted_new_slips"] == 1
        assert candidate["daily_slate"]["generated_slips_today"] == 1
        assert candidate["daily_slate"]["remaining_generation_slots"] == 9
        assert candidate["daily_slate"]["ignored_unqualified_historical_snapshot_count"] == 0
    finally:
        connection.close()


def test_daily_slip_cap_ignores_legacy_snapshots_without_acceptance_metadata(tmp_path):
    from sports_market_store import apply_daily_slip_cap, record_slip_snapshot

    connection = connect(tmp_path / "daily-slip-cap-unqualified-legacy.sqlite3")
    try:
        record_slip_snapshot(connection, {
            "generated_at": "2026-12-13T08:00:00+00:00",
            "date_utc": "2026-12-13",
            "slips": [{
                "legs": [
                    {"event_id": "legacy-a"},
                    {"event_id": "legacy-b"},
                ],
            }],
        })
        candidate = {
            "generated_at": "2026-12-13T09:00:00+00:00",
            "date_utc": "2026-12-13",
            "slips": [{
                "legs": [
                    {"event_id": "new-a"},
                    {"event_id": "new-b"},
                ],
            }],
        }
        apply_daily_slip_cap(connection, candidate, target=10)
        assert len(candidate["slips"]) == 1
        assert candidate["daily_slate"]["generated_slips_today"] == 1
        assert candidate["daily_slate"]["ignored_unqualified_historical_snapshot_count"] == 1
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


from sports_intelligence_service import summarize_event_market_intelligence


MARKET_INTEL_NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)


def _market_intel_event():
    return {
        "event_id": "fixture:market-intel-1",
        "competition_id": "eng_premier_league",
        "sport": "football",
        "start_time": "2026-12-20T15:00:00Z",
        "participant_a": "Arsenal",
        "participant_b": "Liverpool",
        "status": "scheduled",
        "provider": "test",
        "source_observed_at": "2026-12-19T11:59:00Z",
    }


def _market_intel_quote(book, selection, odds, captured="2026-12-19T11:59:00Z", market="1x2", point=None):
    return {
        "event_id": "fixture:market-intel-1",
        "competition_id": "eng_premier_league",
        "sport": "football",
        "market": market,
        "selection": selection,
        "odds": odds,
        "provider": book.casefold().replace(" ", "_"),
        "bookmaker": book,
        "point": point,
        "captured_at": captured,
    }


def _three_market_intel_books():
    quotes = []
    prices = {
        "Book A": {"Arsenal": 2.00, "Draw": 3.50, "Liverpool": 4.00},
        "Book B": {"Arsenal": 1.95, "Draw": 3.60, "Liverpool": 4.10},
        "Book C": {"Arsenal": 2.10, "Draw": 3.40, "Liverpool": 3.90},
    }
    for book, outcomes in prices.items():
        for selection, odds in outcomes.items():
            quotes.append(_market_intel_quote(book, selection, odds))
    return quotes


def test_event_intelligence_summarizes_complete_bookmaker_prices_without_prediction_claims():
    result = summarize_event_market_intelligence(
        _market_intel_event(), _three_market_intel_books(),
        now=MARKET_INTEL_NOW, max_age_minutes=15,
    )
    assert result["analysis_status"] == "market_data_available"
    assert result["data_quality"]["fresh_quote_count"] == 9
    market = result["markets"][0]
    assert market["status"] == "multi_bookmaker_complete"
    assert market["bookmaker_count"] == 3
    assert market["complete_bookmaker_count"] == 3
    home = next(item for item in market["outcomes"] if item["selection"] == "Arsenal")
    assert home["best_odds"] == 2.1
    assert home["best_price_bookmaker"] == "Book C"
    assert 0 < home["market_implied_consensus_probability"] < 1
    assert result["prediction"]["status"] == "unavailable_unvalidated"


def test_event_intelligence_excludes_incomplete_book_snapshots_from_consensus():
    quotes = [
        quote for quote in _three_market_intel_books()
        if not (quote["bookmaker"] == "Book C" and quote["selection"] == "Draw")
    ]
    result = summarize_event_market_intelligence(_market_intel_event(), quotes, now=MARKET_INTEL_NOW)
    market = result["markets"][0]
    assert market["bookmaker_count"] == 3
    assert market["complete_bookmaker_count"] == 2
    assert market["status"] == "two_bookmaker_complete"
    assert all(item["market_implied_consensus_probability"] is not None for item in market["outcomes"])


def test_event_intelligence_reports_stale_quotes_without_using_them():
    quotes = [
        _market_intel_quote("Book A", "Arsenal", 2.0, "2026-12-19T11:40:00Z"),
        _market_intel_quote("Book A", "Draw", 3.5, "2026-12-19T11:40:00Z"),
        _market_intel_quote("Book A", "Liverpool", 4.0, "2026-12-19T11:40:00Z"),
    ]
    result = summarize_event_market_intelligence(_market_intel_event(), quotes, now=MARKET_INTEL_NOW)
    assert result["analysis_status"] == "insufficient_fresh_market_data"
    assert result["data_quality"]["fresh_quote_count"] == 0
    assert result["data_quality"]["stale_quote_count"] == 3
    assert result["markets"] == []


def test_event_intelligence_does_not_normalize_overlapping_double_chance_prices():
    quotes = []
    for book in ("Book A", "Book B"):
        for selection, odds in (("1X", 1.25), ("12", 1.30), ("X2", 1.75)):
            quotes.append(_market_intel_quote(book, selection, odds, market="double_chance"))
    result = summarize_event_market_intelligence(_market_intel_event(), quotes, now=MARKET_INTEL_NOW)
    market = result["markets"][0]
    assert market["complete_bookmaker_count"] == 2
    assert all(item["market_implied_consensus_probability"] is None for item in market["outcomes"])


def test_event_intelligence_uses_all_fresh_snapshots_for_market_movement():
    quotes = []
    for book, old, new in (
        ("Book A", (2.10, 3.50, 4.00), (2.00, 3.60, 4.10)),
        ("Book B", (2.05, 3.45, 4.05), (1.98, 3.55, 4.15)),
    ):
        for selection, old_odds, new_odds in zip(("Arsenal", "Draw", "Liverpool"), old, new):
            quotes.append(_market_intel_quote(book, selection, old_odds, "2026-12-19T11:45:00Z"))
            quotes.append(_market_intel_quote(book, selection, new_odds, "2026-12-19T11:59:00Z"))
    result = summarize_event_market_intelligence(_market_intel_event(), quotes, now=MARKET_INTEL_NOW)
    movement = [
        item for item in result["markets"][0]["price_movement"]
        if item["selection"] == "Arsenal"
    ]
    assert len(movement) == 2
    assert all(item["direction"] == "SHORTENING" for item in movement)


def test_event_intelligence_normalizes_home_away_labels_across_providers():
    quotes = []
    books = {
        "Book A": {"Home": 2.0, "Draw": 3.5, "Away": 4.0},
        "Book B": {"Arsenal": 1.95, "Draw": 3.6, "Liverpool": 4.1},
        "Book C": {"1": 2.1, "X": 3.4, "2": 3.9},
    }
    for bookmaker, outcomes in books.items():
        for selection, odds in outcomes.items():
            quotes.append(_market_intel_quote(bookmaker, selection, odds))
    result = summarize_event_market_intelligence(_market_intel_event(), quotes, now=MARKET_INTEL_NOW)
    market = result["markets"][0]
    assert market["complete_bookmaker_count"] == 3
    assert {item["selection"] for item in market["outcomes"]} == {"Arsenal", "Draw", "Liverpool"}


def test_event_intelligence_rejects_incomplete_three_way_result_market():
    quotes = []
    for bookmaker in ("Book A", "Book B", "Book C"):
        quotes.extend([
            _market_intel_quote(bookmaker, "Home", 2.0),
            _market_intel_quote(bookmaker, "Away", 4.0),
        ])
    result = summarize_event_market_intelligence(_market_intel_event(), quotes, now=MARKET_INTEL_NOW)
    market = result["markets"][0]
    assert market["complete_bookmaker_count"] == 0
    assert all(item["market_implied_consensus_probability"] is None for item in market["outcomes"])


def test_event_intelligence_reference_edge_uses_only_complete_books_and_excludes_best_book():
    quotes = _three_market_intel_books()
    quotes.append(_market_intel_quote("Book D", "Arsenal", 2.30))
    result = summarize_event_market_intelligence(
        _market_intel_event(), quotes, now=MARKET_INTEL_NOW,
    )
    market = result["markets"][0]
    home = next(item for item in market["outcomes"] if item["selection"] == "Arsenal")

    assert market["bookmaker_count"] == 4
    assert market["complete_bookmaker_count"] == 3
    assert home["best_odds"] == 2.30
    assert home["best_price_bookmaker"] == "Book D"
    assert home["best_price_is_from_complete_market"] is False
    assert home["complete_bookmakers_offering"] == 3
    assert home["best_complete_odds"] == 2.10
    assert home["best_complete_price_bookmaker"] == "Book C"
    assert home["market_reference_bookmakers"] == ["Book A", "Book B"]
    assert home["market_reference_bookmaker_count"] == 2
    assert home["market_reference_edge_method"] == (
        "leave_best_complete_price_bookmaker_out_no_vig_consensus"
    )
    assert home["market_reference_edge_percent"] == pytest.approx(2.75, abs=0.02)


def test_event_intelligence_does_not_publish_reference_edge_for_overlapping_markets():
    quotes = []
    for bookmaker, prices in {
        "Book A": {"1X": 1.3, "12": 1.3, "X2": 1.7},
        "Book B": {"1X": 1.31, "12": 1.29, "X2": 1.68},
    }.items():
        for selection, odds in prices.items():
            quotes.append(_market_intel_quote(bookmaker, selection, odds, market="double_chance"))
    result = summarize_event_market_intelligence(
        _market_intel_event(), quotes, now=MARKET_INTEL_NOW,
    )
    assert all(
        outcome["market_reference_edge_percent"] is None
        for outcome in result["markets"][0]["outcomes"]
    )


def _result(**overrides):
    result = {
        "event_id": "nba-game-1",
        "competition_id": "nba",
        "sport": "basketball",
        "provider": "espn",
        "provider_event_id": "espn-evt-1",
        "start_time": "2026-12-09T19:00:00Z",
        "participant_a": "Team A",
        "participant_b": "Team B",
        "score_a": 105,
        "score_b": 98,
        "outcome": "a",
        "match_method": "canonical_event_id",
        "observed_at": "2026-12-10T02:00:00Z",
        "source_url": "https://site.api.espn.com/scoreboard",
    }
    result.update(overrides)
    return result


def test_event_result_ledger_is_append_only_and_exact_replays_are_idempotent(tmp_path):
    connection = connect(tmp_path / "sports-results.sqlite3")
    first = record_event_result(connection, _result())
    replay = record_event_result(connection, _result())
    correction = record_event_result(connection, _result(
        score_a=104, score_b=98, outcome="a",
        observed_at="2026-12-10T02:30:00Z",
    ))

    assert first["inserted"] is True
    assert replay["inserted"] is False
    assert replay["result_id"] == first["result_id"]
    assert correction["inserted"] is True
    results = list_event_results(connection, "nba-game-1")
    assert len(results) == 2
    assert {item["score_a"] for item in results} == {104, 105}
    report = result_coverage_report(connection)
    assert report["event_count"] == 1
    assert report["observation_count"] == 2
    assert report["score_variant_event_count"] == 1
    connection.close()


def test_event_result_ledger_rejects_inconsistent_score_outcomes(tmp_path):
    connection = connect(tmp_path / "sports-results-invalid.sqlite3")
    with pytest.raises(ValueError, match="does not match"):
        record_event_result(connection, _result(outcome="b"))
    connection.close()


def test_recent_event_observation_list_returns_latest_row_per_event(tmp_path):
    connection = connect(tmp_path / "sports-results-observations.sqlite3")
    record_event(connection, _event("2026-12-08T16:00:00Z"))
    record_event(connection, _event("2026-12-08T17:00:00Z"))
    events = list_recent_event_observations(
        connection, "2026-12-08T00:00:00Z", limit=10,
    )
    assert len(events) == 1
    assert events[0]["observed_at"] == "2026-12-08T17:00:00+00:00"
    assert events[0]["event"]["event_id"] == "nba-game-1"
    connection.close()


def test_result_history_has_competition_scoped_ordering_index(tmp_path):
    connection = connect(tmp_path / "result-history-index.sqlite3")
    try:
        indexes = {
            row["name"] for row in connection.execute(
                "PRAGMA index_list(sport_event_results)"
            ).fetchall()
        }
        assert "idx_sport_results_competition_start" in indexes
    finally:
        connection.close()



def test_bulk_ingest_helpers_can_skip_unneeded_database_id_lookups(tmp_path):
    connection = connect(tmp_path / "bulk-ingest-no-id.sqlite3")
    try:
        event_result = record_event(connection, _event(), return_id=False)
        quote_result = record_market_quote(connection, _quote(), return_id=False)
        event_replay = record_event(connection, _event(), return_id=False)
        quote_replay = record_market_quote(connection, _quote(), return_id=False)

        assert event_result == {"inserted": True}
        assert quote_result == {"inserted": True}
        assert event_replay == {"inserted": False}
        assert quote_replay == {"inserted": False}
    finally:
        connection.close()
