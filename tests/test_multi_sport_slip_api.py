from datetime import datetime, timezone
import json
import inspect

import pytest
from fastapi.testclient import TestClient

import main
from sports_market_store import connect


def test_multi_sport_endpoint_defaults_to_all_registered_sports(monkeypatch):
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(":memory:"))
    result = main.build_automatic_multi_sport_slip_proposals()
    assert result["sports_considered"] == 14
    assert result["status"] == "no_qualifying_slips"
    assert result["automated_bet_placement"] is False
    assert result["approval_required"] is True


def test_multi_sport_endpoint_can_filter_sports(monkeypatch):
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(":memory:"))
    result = main.build_automatic_multi_sport_slip_proposals(sports="basketball,tennis")
    assert result["sports_considered"] == 2
    assert set(result["sport_coverage"]) == {"basketball", "tennis"}


def test_multi_sport_endpoint_archives_generated_snapshot(monkeypatch, tmp_path):
    database_path = tmp_path / "api-slip-history.sqlite3"
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(database_path))
    result = main.build_automatic_multi_sport_slip_proposals()
    assert result["archive"]["saved"] is True
    assert result["archive"]["new_snapshot"] is True
    history = main.get_multi_sport_slip_history()
    assert history["count"] == 1
    assert history["snapshots"][0]["snapshot_id"] == result["archive"]["snapshot_id"]
    assert "payload" not in history["snapshots"][0]



def test_public_slip_endpoint_returns_only_small_preview(monkeypatch, tmp_path):
    database_path = tmp_path / "preview.sqlite3"
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(database_path))
    full_result = {
        "generated_at": "2026-12-09T12:00:00+00:00",
        "status": "proposed",
        "eligible_slip_count": 4,
        "candidate_count": 9,
        "slips": [{
            "slip_number": i,
            "legs": [{
                "event_id": f"event-{i}", "sport": "basketball", "competition": "NBA",
                "kickoff": "2026-12-10T20:00:00Z", "market": "moneyline",
                "selection": "Team A", "odds": 1.75,
            }],
        } for i in range(4)],
        "candidate_pool": [{"candidate": i} for i in range(9)],
        "filters": {},
    }
    monkeypatch.setattr(main, "build_multi_sport_slips", lambda *args, **kwargs: full_result)
    preview = main.build_automatic_multi_sport_slip_proposals()
    assert len(preview["slips"]) == 1
    assert len(preview["candidate_pool"]) == 3
    assert preview["eligible_slip_count"] == 1
    assert preview["total_eligible_slip_count"] == 4
    assert preview["premium_access_required_for_full_feed"] is True

    snapshot = main.get_multi_sport_slip_snapshot(preview["archive"]["snapshot_id"])
    assert len(snapshot["payload"]["slips"]) == 1
    assert len(snapshot["payload"]["candidate_pool"]) == 3


def test_internal_builder_can_return_full_feed_with_bearer_token(monkeypatch, tmp_path):
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "internal-test-token")
    database_path = tmp_path / "premium-full-feed.sqlite3"
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(database_path))
    full_result = {
        "generated_at": "2026-12-09T12:00:00+00:00",
        "status": "proposed",
        "eligible_slip_count": 4,
        "candidate_count": 9,
        "slips": [{
            "slip_number": i,
            "legs": [{
                "event_id": f"event-{i}", "sport": "basketball", "competition": "NBA",
                "kickoff": "2026-12-10T20:00:00Z", "market": "moneyline",
                "selection": "Team A", "odds": 1.75,
            }],
        } for i in range(4)],
        "candidate_pool": [{"candidate": i} for i in range(9)],
        "filters": {},
    }
    monkeypatch.setattr(main, "build_multi_sport_slips", lambda *args, **kwargs: full_result)
    result = main.build_automatic_multi_sport_slip_proposals(preview=False, authorization="Bearer internal-test-token")
    assert len(result["slips"]) == 4
    assert len(result["candidate_pool"]) == 9
    assert result["eligible_slip_count"] == 4
    assert result["candidate_count"] == 9
    assert result["preview"] is False
    assert result["premium_access_required_for_full_feed"] is False



def test_full_multi_sport_feed_rejects_missing_or_invalid_internal_token(monkeypatch):
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "internal-test-token")
    with pytest.raises(main.HTTPException) as error:
        main.build_automatic_multi_sport_slip_proposals(
            preview=False, authorization="Bearer wrong-token"
        )
    assert error.value.status_code == 401


def test_full_multi_sport_feed_fails_closed_when_internal_token_is_not_configured(monkeypatch):
    monkeypatch.delenv("SPORTS_MACHINE_INGEST_TOKEN", raising=False)
    with pytest.raises(main.HTTPException) as error:
        main.build_automatic_multi_sport_slip_proposals(
            preview=False, authorization="Bearer anything"
        )
    assert error.value.status_code == 503



def test_repeated_identical_slip_signature_is_new_on_next_nairobi_day(monkeypatch, tmp_path):
    database_path = tmp_path / "replayed-slip-ledger.sqlite3"
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(database_path))
    full_result = {
        "generated_at": "2026-12-09T12:00:00+00:00",
        "status": "proposed",
        "eligible_slip_count": 1,
        "candidate_count": 1,
        "slips": [{
            "slip_number": 1,
            "legs": [{
                "event_id": "event-replay", "sport": "basketball", "competition": "NBA",
                "kickoff": "2026-12-10T20:00:00Z", "market": "moneyline",
                "selection": "Team A", "odds": 1.75,
            }],
        }],
        "candidate_pool": [],
        "filters": {},
    }
    from copy import deepcopy

    results = [
        deepcopy(full_result),
        {**deepcopy(full_result), "generated_at": "2026-12-10T12:15:00+00:00"},
    ]
    monkeypatch.setattr(
        main, "build_multi_sport_slips",
        lambda *args, **kwargs: results.pop(0),
    )
    first = main.build_automatic_multi_sport_slip_proposals()
    second = main.build_automatic_multi_sport_slip_proposals()
    assert first["daily_slate"]["date_eat"] == "2026-12-09"
    assert second["daily_slate"]["date_eat"] == "2026-12-10"
    assert first["archive"]["snapshot_id"] != second["archive"]["snapshot_id"]
    assert second["settlement_ledger"]["recorded_slips"] == 1
    connection = connect(database_path)
    try:
        first_row = connection.execute(
            "SELECT generated_at FROM settled_slips WHERE slip_id = ?",
            (f"{first['archive']['snapshot_id']}:1",),
        ).fetchone()
        second_row = connection.execute(
            "SELECT generated_at FROM settled_slips WHERE slip_id = ?",
            (f"{second['archive']['snapshot_id']}:1",),
        ).fetchone()
        assert first_row["generated_at"] == "2026-12-09T12:00:00+00:00"
        assert second_row["generated_at"] == "2026-12-10T12:15:00+00:00"
    finally:
        connection.close()


def test_espn_settlement_route_requires_ingestion_token(monkeypatch):
    monkeypatch.delenv("SPORTS_MACHINE_INGEST_TOKEN", raising=False)
    with pytest.raises(main.HTTPException) as error:
        main.ingest_espn_slip_settlements("basketball_nba", authorization="Bearer x")
    assert error.value.status_code == 503


def test_espn_settlement_route_rejects_invalid_token(monkeypatch):
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "secret-token")
    with pytest.raises(main.HTTPException) as error:
        main.ingest_espn_slip_settlements("basketball_nba", authorization="Bearer wrong")
    assert error.value.status_code == 401


def test_espn_settlement_route_validates_sport_mapping(monkeypatch):
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "secret-token")
    with pytest.raises(main.HTTPException) as error:
        main.ingest_espn_slip_settlements("cricket_unknown", authorization="Bearer secret-token")
    assert error.value.status_code == 422


def test_espn_settlement_route_calls_feed_and_adapter(monkeypatch, tmp_path):
    database_path = tmp_path / "espn-route.sqlite3"
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "secret-token")
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(database_path))
    feed = {
        "provider": "espn",
        "sport_key": "basketball_nba",
        "source_url": "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard",
        "fetched_at": "2026-12-14T01:00:00Z",
        "events": [],
    }
    monkeypatch.setattr(main, "fetch_espn_scores", lambda **kwargs: feed)
    result = main.ingest_espn_slip_settlements(
        "basketball_nba", authorization="Bearer secret-token"
    )
    assert result["provider"] == "espn"
    assert result["status"] == "completed"
    assert result["observations_recorded"] == 0



def test_odds_api_settlement_route_requires_ingestion_token(monkeypatch):
    monkeypatch.delenv("SPORTS_MACHINE_INGEST_TOKEN", raising=False)
    with pytest.raises(main.HTTPException) as error:
        main.ingest_odds_api_slip_settlements("nba", authorization="Bearer x")
    assert error.value.status_code == 503


def test_odds_api_settlement_route_requires_explicit_competition_mapping(monkeypatch):
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "secret-token")
    monkeypatch.delenv("THE_ODDS_API_MAPPINGS", raising=False)
    with pytest.raises(main.HTTPException) as error:
        main.ingest_odds_api_slip_settlements(
            "nba", authorization="Bearer secret-token"
        )
    assert error.value.status_code == 503


def test_odds_api_settlement_route_fetches_only_explicit_mapped_feed(monkeypatch, tmp_path):
    database_path = tmp_path / "odds-api-route.sqlite3"
    connection = connect(database_path)
    from slip_result_ledger import record_proposed_slip, get_slip_settlement
    record_proposed_slip(
        connection,
        slip_id="route-slip",
        source_snapshot_id="snapshot",
        generated_at="2026-12-13T12:00:00Z",
        slip={"legs": [{
            "event_id": "route-event",
            "sport": "basketball",
            "competition": "NBA",
            "kickoff": "2026-12-13T20:00:00Z",
            "market": "moneyline",
            "selection": "Boston Celtics",
            "odds": 1.80,
            "participant_a": "Boston Celtics",
            "participant_b": "New York Knicks",
        }]},
    )
    connection.close()
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "secret-token")
    mapping = {
        "competition_id": "nba", "sport": "basketball",
        "provider_sport_key": "basketball_nba",
        "markets": ["moneyline"], "provider_markets": ["h2h"],
    }
    monkeypatch.setenv("THE_ODDS_API_MAPPINGS", json.dumps([mapping]))
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(database_path))
    feed = {
        "provider": "the_odds_api",
        "sport_key": "basketball_nba",
        "source_url": "https://api.the-odds-api.com/v4/sports/basketball_nba/scores/",
        "fetched_at": "2026-12-14T01:00:00Z",
        "events": [{
            "id": "route-event",
            "commence_time": "2026-12-13T20:00:00Z",
            "home_team": "Boston Celtics",
            "away_team": "New York Knicks",
            "completed": True,
            "scores": [
                {"name": "Boston Celtics", "score": "110"},
                {"name": "New York Knicks", "score": "100"},
            ],
        }],
    }

    class FakeOddsApi:
        def fetch_scores(self, *, sport_key, days_from):
            assert sport_key == "basketball_nba"
            assert days_from == 3
            return feed

    monkeypatch.setattr(main, "TheOddsApi", FakeOddsApi)
    result = main.ingest_odds_api_slip_settlements(
        "nba", authorization="Bearer secret-token"
    )
    assert result["observations_recorded"] == 1
    connection = connect(database_path)
    try:
        assert get_slip_settlement(connection, "route-slip")["status"] == "WON"
    finally:
        connection.close()



def test_settlement_readiness_reports_configuration_without_leaking_secrets(monkeypatch):
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "secret-token")
    monkeypatch.setenv("THE_ODDS_API_KEY", "private-api-key")
    monkeypatch.setenv("SPORTS_MARKET_DATABASE_URL", "postgresql://hidden")
    monkeypatch.setenv("THE_ODDS_API_MAPPINGS", json.dumps([{
        "competition_id": "nba", "sport": "basketball",
        "provider_sport_key": "basketball_nba",
    }]))
    result = main.get_slip_settlement_readiness()
    encoded = json.dumps(result)
    assert result["status"] == "ready"
    assert result["storage_backend"] == "postgres"
    assert result["durable_storage_configured"] is True
    assert result["the_odds_api_mappings"]["count"] == 1
    assert result["automated_settlement_schedule_enabled"] is False
    assert "secret-token" not in encoded
    assert "private-api-key" not in encoded


def test_settlement_readiness_flags_ephemeral_sqlite_without_secrets(monkeypatch):
    for key in ("SPORTS_MACHINE_INGEST_TOKEN", "THE_ODDS_API_KEY",
                "SPORTS_MARKET_DATABASE_URL", "DATABASE_URL", "THE_ODDS_API_MAPPINGS"):
        monkeypatch.delenv(key, raising=False)
    result = main.get_slip_settlement_readiness()
    assert result["status"] == "configuration_required"
    assert result["storage_backend"] == "local_sqlite"
    assert result["durable_storage_configured"] is False
    assert result["ingestion_token_configured"] is False


def test_slip_api_defaults_enforce_fifteen_minute_quote_freshness():
    for endpoint in (
        main.build_automatic_multi_sport_slip_proposals,
        main.build_automatic_football_slip_proposals,
        main.premium_automatic_slips,
    ):
        assert inspect.signature(endpoint).parameters["max_quote_age_minutes"].default == 15
        assert inspect.signature(endpoint).parameters["max_combined_odds"].default == 20.0


def test_internal_and_public_full_slip_feed_blocks_unvalidated_model_outputs(monkeypatch, tmp_path):
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "internal-test-token")
    monkeypatch.setenv("REQUIRE_VALIDATED_MODEL_FOR_PUBLICATION", "true")
    database_path = tmp_path / "validated-model-gate.sqlite3"
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(database_path))
    monkeypatch.setattr(main, "apply_daily_slip_cap", lambda connection, result, target: result)
    unvalidated = {
        "generated_at": "2026-12-19T12:00:00+00:00",
        "status": "proposed",
        "eligible_slip_count": 1,
        "candidate_count": 2,
        "slips": [{
            "slip_number": 1,
            "leg_count": 2,
            "legs": [
                {"sport": "basketball", "competition_id": "nba", "market": "moneyline",
                 "selection": "Team A", "odds": 1.8, "probability_source": "mean_no_vig_bookmaker_consensus"},
                {"sport": "basketball", "competition_id": "nba", "market": "moneyline",
                 "selection": "Team C", "odds": 1.8, "probability_source": "mean_no_vig_bookmaker_consensus"},
            ],
        }],
        "candidate_pool": [],
        "filters": {},
    }
    monkeypatch.setattr(main, "build_multi_sport_slips", lambda *args, **kwargs: unvalidated)

    result = main.build_automatic_multi_sport_slip_proposals(
        preview=False,
        authorization="Bearer internal-test-token",
    )

    assert result["status"] == "no_validated_independent_model"
    assert result["slips"] == []
    assert result["eligible_slip_count"] == 0
    assert result["model_validation_gate"] == {
        "required": True,
        "validated_slips": 0,
        "rejected_unvalidated_slips": 1,
        "status": "blocked_no_validated_independent_model",
    }
    snapshot = main.get_multi_sport_slip_snapshot(result["archive"]["snapshot_id"])
    assert snapshot["payload"]["slips"] == []


def test_empty_daily_filtered_slips_are_not_mislabeled_as_model_failure(monkeypatch, tmp_path):
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "internal-test-token")
    monkeypatch.setenv("REQUIRE_VALIDATED_MODEL_FOR_PUBLICATION", "true")
    database_path = tmp_path / "daily-filter-model-gate.sqlite3"
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(database_path))

    def daily_cap(connection, result, target):
        result["slips"] = []
        result["eligible_slip_count"] = 0
        result["status"] = "no_new_daily_slips_due_to_used_fixtures"
        result["daily_slate"] = {
            "candidate_slips_before_daily_cap": 4,
            "accepted_new_slips": 0,
            "daily_cap_rejected_count": 4,
            "daily_cap_rejected_used_fixture_count": 4,
            "generation_cap_reached": False,
        }
        return result

    monkeypatch.setattr(main, "apply_daily_slip_cap", daily_cap)
    monkeypatch.setattr(main, "build_multi_sport_slips", lambda *args, **kwargs: {
        "generated_at": "2026-12-20T13:45:00+00:00",
        "date_utc": "2026-12-20",
        "status": "proposed",
        "eligible_slip_count": 4,
        "candidate_count": 3,
        "slips": [{
            "slip_number": 1,
            "leg_count": 2,
            "legs": [{"event_id": "event-a"}, {"event_id": "event-b"}],
        }],
        "candidate_pool": [],
        "filters": {},
    })

    result = main.build_automatic_multi_sport_slip_proposals(
        preview=False,
        authorization="Bearer internal-test-token",
    )

    assert result["status"] == "no_new_daily_slips_due_to_used_fixtures"
    assert result["eligible_slip_count"] == 0
    assert result["model_validation_gate"] == {
        "required": True,
        "validated_slips": 0,
        "rejected_unvalidated_slips": 0,
        "status": "no_new_slips_due_to_daily_fixture_uniqueness",
    }


def test_slip_model_gate_accepts_only_registry_validated_independent_probabilities(monkeypatch):
    monkeypatch.setattr(main, "get_validated_market_model", lambda *args: {"status": "validated"})
    slip = {
        "legs": [{
            "probability_source": "independent_model",
            "model_probability": 0.72,
            "model_version": "independent_elo_v1",
            "sport": "basketball",
            "competition_id": "nba",
            "market": "moneyline",
        }, {
            "probability_source": "independent_model",
            "model_probability": 0.68,
            "model_version": "independent_elo_v1",
            "sport": "basketball",
            "competition_id": "nba",
            "market": "moneyline",
        }],
    }
    assert main._slip_has_validated_independent_model(slip) is True



def test_public_automatic_slip_http_route_is_registered_and_returns_preview(monkeypatch):
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(":memory:"))
    response = TestClient(main.app).get("/slips/automatic?preview=true")
    assert response.status_code == 200
    payload = response.json()
    assert payload["preview"] is True
    assert payload["premium_access_required_for_full_feed"] is True
