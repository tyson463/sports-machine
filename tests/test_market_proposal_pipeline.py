from datetime import datetime, timedelta, timezone

from market_model_registry import VALIDATED_MARKET_MODELS
from market_proposal_pipeline import run_market_proposal_pipeline
from slip_proposal_store import connect, get_proposal


NOW = datetime(2026, 12, 8, 18, 0, tzinfo=timezone.utc)


def _event(event_id, home):
    return {
        "event_id": event_id,
        "competition_id": "eng_premier_league",
        "sport": "football",
        "start_time": (NOW + timedelta(hours=3)).isoformat(),
        "home_or_player_a": home,
        "away_or_player_b": "Opponent " + event_id,
        "status": "scheduled",
    }


def _quote(event_id, home):
    return {
        "event_id": event_id,
        "competition_id": "eng_premier_league",
        "sport": "football",
        "market": "1x2",
        "selection": home,
        "odds": 2.0,
        "provider": "test-provider",
        "bookmaker": "test-book",
        "captured_at": (NOW - timedelta(seconds=20)).isoformat(),
    }


def _estimate(home):
    return {
        "market": "1x2",
        "selection": home,
        "model_probability": 0.6,
        "model_version": "football-1x2-v1",
    }


def _inputs():
    return [
        {
            "event": _event("event-1", "Team A"),
            "quotes": [_quote("event-1", "Team A")],
            "model_estimates": [_estimate("Team A")],
        },
        {
            "event": _event("event-2", "Team B"),
            "quotes": [_quote("event-2", "Team B")],
            "model_estimates": [_estimate("Team B")],
        },
    ]


def _register_model(monkeypatch):
    monkeypatch.setitem(VALIDATED_MARKET_MODELS, "football-1x2-v1", {
        "model_version": "football-1x2-v1",
        "sport": "football",
        "competition_id": "eng_premier_league",
        "market": "1x2",
        "status": "validated",
        "validation_report_id": "report-001",
        "sample_size": 500,
        "validated_at": NOW.isoformat(),
        "confidence_interval_95": [0.01, 0.05],
        "odds_used": False,
    })


def test_pipeline_stores_versioned_proposal_only_from_trusted_model_estimates(tmp_path, monkeypatch):
    _register_model(monkeypatch)
    connection = connect(tmp_path / "proposal-pipeline.sqlite3")
    try:
        result = run_market_proposal_pipeline(
            connection,
            _inputs(),
            {"mode": "combine", "slip_count": 1, "min_legs": 2, "max_legs": 2},
            optimizer_version="mmse-v1",
            now=NOW,
            proposal_id="pipeline-proposal",
        )
        assert result["status"] == "proposal_stored"
        assert result["candidate_count"] == 2
        assert result["eligible_count"] == 2
        stored = get_proposal(connection, "pipeline-proposal")
        assert stored["status"] == "proposed"
        assert stored["optimizer_version"] == "mmse-v1"
        assert stored["payload"]["approval_required"] is True
    finally:
        connection.close()


def test_pipeline_does_not_store_when_models_are_unvalidated(tmp_path):
    inputs = _inputs()
    for item in inputs:
        item.pop("model_estimates")
    connection = connect(tmp_path / "no-model.sqlite3")
    try:
        result = run_market_proposal_pipeline(
            connection,
            inputs,
            {"mode": "both", "min_legs": 2, "max_legs": 2},
            optimizer_version="mmse-v1",
            now=NOW,
        )
        assert result["status"] == "no_eligible_candidates"
        assert result["proposal"] is None
    finally:
        connection.close()


def test_pipeline_does_not_store_when_objective_cannot_be_met(tmp_path, monkeypatch):
    _register_model(monkeypatch)
    connection = connect(tmp_path / "no-slip.sqlite3")
    try:
        result = run_market_proposal_pipeline(
            connection,
            _inputs(),
            {"mode": "combine", "min_legs": 3, "max_legs": 3},
            optimizer_version="mmse-v1",
            now=NOW,
        )
        assert result["status"] == "no_qualifying_slips"
        assert result["stored"] is False
    finally:
        connection.close()


def test_stored_proposal_contains_quote_and_model_provenance(tmp_path, monkeypatch):
    _register_model(monkeypatch)
    connection = connect(tmp_path / "provenance.sqlite3")
    try:
        result = run_market_proposal_pipeline(
            connection,
            _inputs(),
            {"mode": "combine", "min_legs": 2, "max_legs": 2},
            optimizer_version="mmse-v1",
            now=NOW,
            proposal_id="provenance-proposal",
        )
        stored = get_proposal(connection, "provenance-proposal")
        snapshots = stored["payload"]["candidate_snapshots"]
        assert len(snapshots) == 2
        assert snapshots[0]["provider"] == "test-provider"
        assert snapshots[0]["bookmaker"] == "test-book"
        assert snapshots[0]["captured_at"]
        assert snapshots[0]["model_version"] == "football-1x2-v1"
        assert stored["payload"]["eligible_candidate_count"] == 2
    finally:
        connection.close()
