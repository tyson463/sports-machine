from datetime import datetime, timezone

import pytest

from provider_sync import sync_mappings
from sports_data_contracts import validate_event_payload
from sports_market_store import connect, list_event_observations, list_market_quotes


class FakeAdapter:
    provider_id = "the_odds_api"

    def list_sports(self):
        return [{"provider_sport_key": "basketball_nba", "active": True}]

    def map_provider_markets(self, sport, provider_markets):
        if not provider_markets:
            raise ValueError("provider_markets must be a non-empty list of strings")
        return sorted({
            {"h2h": "moneyline", "spreads": "spread", "totals": "game_totals"}[key]
            for key in provider_markets
        })

    def fetch_odds(self, *, sport_key, competition_id, sport, regions="uk", markets=None):
        assert sport_key == "basketball_nba"
        now = datetime.now(timezone.utc).isoformat()
        event = validate_event_payload({
            "event_id": "sync-event-1",
            "competition_id": competition_id,
            "sport": sport,
            "start_time": "2026-12-09T19:00:00Z",
            "home_or_player_a": "Boston",
            "away_or_player_b": "New York",
            "status": "scheduled",
            "provider": self.provider_id,
            "source_observed_at": now,
        })
        quotes = [{
            "event_id": "sync-event-1",
            "competition_id": competition_id,
            "sport": sport,
            "market": "moneyline",
            "selection": "Boston",
            "odds": 1.8,
            "provider": self.provider_id,
            "captured_at": now,
        }]
        return {
            "provider": self.provider_id,
            "event_count": 1,
            "quote_count": 1,
            "events": [event],
            "quotes": quotes,
        }


def _mapping():
    return [{
        "competition_id": "nba",
        "sport": "basketball",
        "provider_sport_key": "basketball_nba",
        "markets": ["moneyline"],
        "provider_markets": ["h2h"],
    }]


def test_sync_validates_mapping_and_persists_live_provider_snapshot(tmp_path):
    connection = connect(tmp_path / "sync.sqlite3")
    try:
        result = sync_mappings(
            FakeAdapter(), connection, _mapping(),
            discovered_sports=FakeAdapter().list_sports(),
        )
        assert result[0]["status"] == "ingested"
        assert result[0]["events_inserted"] == 1
        assert result[0]["quotes_inserted"] == 1
        assert len(list_event_observations(connection, "sync-event-1")) == 1
        assert len(list_market_quotes(connection, "sync-event-1")) == 1
    finally:
        connection.close()


def test_sync_refuses_unmapped_or_inactive_provider_sport(tmp_path):
    connection = connect(tmp_path / "inactive.sqlite3")
    try:
        with pytest.raises(ValueError, match="not active or discoverable"):
            sync_mappings(
                FakeAdapter(), connection, _mapping(),
                discovered_sports=[{
                    "provider_sport_key": "basketball_nba", "active": False
                }],
            )
    finally:
        connection.close()


def test_sync_rejects_cross_sport_market_mapping(tmp_path):
    connection = connect(tmp_path / "wrong-market.sqlite3")
    try:
        mapping = _mapping()
        mapping[0]["markets"] = ["both_teams_to_score"]
        with pytest.raises(ValueError, match="not supported for basketball"):
            sync_mappings(
                FakeAdapter(), connection, mapping,
                discovered_sports=FakeAdapter().list_sports(),
            )
    finally:
        connection.close()


def test_sync_requires_explicit_provider_market_keys(tmp_path):
    connection = connect(tmp_path / "no-provider-market.sqlite3")
    try:
        mapping = _mapping()
        mapping[0]["provider_markets"] = []
        with pytest.raises(ValueError, match="provider_markets"):
            sync_mappings(
                FakeAdapter(), connection, mapping,
                discovered_sports=FakeAdapter().list_sports(),
            )
    finally:
        connection.close()


def test_sync_rejects_provider_markets_that_do_not_match_internal_markets(tmp_path):
    connection = connect(tmp_path / "mismatched-market.sqlite3")
    try:
        mapping = _mapping()
        mapping[0]["markets"] = ["spread"]
        mapping[0]["provider_markets"] = ["h2h"]
        with pytest.raises(ValueError, match="map exactly"):
            sync_mappings(
                FakeAdapter(), connection, mapping,
                discovered_sports=FakeAdapter().list_sports(),
            )
    finally:
        connection.close()


def test_sync_rolls_back_entire_snapshot_if_quote_persistence_fails(tmp_path):
    class InvalidQuoteAdapter(FakeAdapter):
        def fetch_odds(self, **kwargs):
            snapshot = super().fetch_odds(**kwargs)
            snapshot["quotes"][0]["odds"] = 1.0
            return snapshot

    connection = connect(tmp_path / "atomic.sqlite3")
    try:
        with pytest.raises(ValueError, match="greater than 1"):
            sync_mappings(
                InvalidQuoteAdapter(), connection, _mapping(),
                discovered_sports=FakeAdapter().list_sports(),
            )
        assert list_event_observations(connection, "sync-event-1") == []
        assert list_market_quotes(connection, "sync-event-1") == []
    finally:
        connection.close()


def test_sync_rejects_reusing_provider_sport_key_for_two_competitions(tmp_path):
    connection = connect(tmp_path / "duplicate-provider-key.sqlite3")
    try:
        mappings = _mapping() + [{
            "competition_id": "wnba",
            "sport": "basketball",
            "provider_sport_key": "basketball_nba",
            "markets": ["moneyline"],
            "provider_markets": ["h2h"],
        }]
        with pytest.raises(ValueError, match="duplicate provider sport key"):
            sync_mappings(
                FakeAdapter(), connection, mappings,
                discovered_sports=FakeAdapter().list_sports(),
            )
    finally:
        connection.close()


def test_sync_requires_boolean_active_flag_for_provider_sport(tmp_path):
    connection = connect(tmp_path / "invalid-active-flag.sqlite3")
    try:
        with pytest.raises(ValueError, match="not active or discoverable"):
            sync_mappings(
                FakeAdapter(), connection, _mapping(),
                discovered_sports=[{
                    "provider_sport_key": "basketball_nba", "active": "false"
                }],
            )
    finally:
        connection.close()


def test_event_sync_continues_after_one_provider_request_fails(tmp_path):
    from provider_sync import sync_event_mappings
    from the_odds_api import ProviderRequestError

    class PartiallyFailingAdapter:
        provider_id = "the_odds_api"

        def fetch_events(self, *, sport_key, competition_id, sport):
            if competition_id == "eng_premier_league":
                raise ProviderRequestError("The Odds API event request failed (HTTP 429)")
            now = datetime.now(timezone.utc).isoformat()
            event = validate_event_payload({
                "event_id": "event-la-liga-1",
                "competition_id": competition_id,
                "sport": sport,
                "start_time": "2026-12-10T19:00:00Z",
                "home_or_player_a": "Barcelona",
                "away_or_player_b": "Real Madrid",
                "status": "scheduled",
                "provider": self.provider_id,
                "source_observed_at": now,
            })
            return {"events": [event]}

    mappings = [
        {"competition_id": "eng_premier_league", "sport": "football", "provider_sport_key": "soccer_epl"},
        {"competition_id": "esp_la_liga", "sport": "football", "provider_sport_key": "soccer_spain_la_liga"},
    ]
    discovered = [{"provider_sport_key": item["provider_sport_key"], "active": True} for item in mappings]
    connection = connect(tmp_path / "partial-events.sqlite3")
    try:
        results = sync_event_mappings(PartiallyFailingAdapter(), connection, mappings, discovered_sports=discovered)
        assert [row["status"] for row in results] == ["provider_error", "events_ingested"]
        assert results[1]["events_inserted"] == 1
        assert len(list_event_observations(connection, "event-la-liga-1")) == 1
    finally:
        connection.close()


def test_provider_sync_passes_backup_booking_keys_to_multi_sport_publisher():
    from pathlib import Path

    workflow = (
        Path(__file__).resolve().parents[1]
        / ".github" / "workflows" / "provider-sync.yml"
    ).read_text(encoding="utf-8")

    assert "FANSPORT_MBC_API_KEYS: ${{ secrets.FANSPORT_MBC_API_KEYS }}" in workflow
    assert "MYBETCODE_API_KEYS: ${{ secrets.MYBETCODE_API_KEYS }}" in workflow
    assert 'REQUIRE_VERIFIED_BOOKING_CODE: "true"' in workflow


def test_provider_sync_requires_explicit_booking_credit_approval():
    from pathlib import Path

    workflow = (
        Path(__file__).resolve().parents[1]
        / ".github" / "workflows" / "provider-sync.yml"
    ).read_text(encoding="utf-8")

    input_block = workflow.split("      attempt_booking_code:", 1)[1].split("      run_the_odds_api:", 1)[0]
    assert "type: boolean" in input_block
    assert "default: false" in input_block
    assert "ATTEMPT_BOOKING_CODE: ${{ inputs.attempt_booking_code }}" in workflow


def test_continuous_publisher_requires_manual_booking_credit_approval_and_fresh_quotes():
    from pathlib import Path

    workflow = (
        Path(__file__).resolve().parents[1]
        / ".github" / "workflows" / "continuous-slip-builder.yml"
    ).read_text(encoding="utf-8")

    input_block = workflow.split("      attempt_booking_code:", 1)[1].split("\n\npermissions:", 1)[0]
    assert "type: boolean" in input_block
    assert "default: false" in input_block
    assert workflow.count("ATTEMPT_BOOKING_CODE:") == 2
    assert "vars.ENABLE_AUTOMATIC_BOOKING_CODES" not in workflow
    assert workflow.count("github.event_name == 'workflow_dispatch' && inputs.attempt_booking_code == true") == 2
    assert "publish_telegram:" in input_block
    assert "inputs.publish_telegram == true" in workflow
    assert "ATTEMPT_BOOKING_CODE: ${{ github.event_name == 'workflow_run'" not in workflow
    assert 'SPORTYBET_DIRECT_BOOKING_ENABLED: "false"' in workflow
    assert 'MAX_QUOTE_AGE_MINUTES: "15"' in workflow
    assert workflow.count("MAX_TELEGRAM_MESSAGES_PER_RUN:") == 2
    assert "max_quote_age_minutes=15&horizon_hours=72" in workflow


def test_one_shot_and_retry_booking_workflows_require_manual_credit_approval():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    for filename in ("one-shot-booking-code.yml", "retry-booking-from-candidate-artifact.yml"):
        workflow = (root / filename).read_text(encoding="utf-8")
        assert "workflow_dispatch:" in workflow
        assert "type: boolean" in workflow
        assert "inputs.attempt_booking_code == true" in workflow
        assert "ATTEMPT_BOOKING_CODE:" in workflow
        assert 'MAX_QUOTE_AGE_MINUTES: "15"' in workflow
    one_shot = (root / "one-shot-booking-code.yml").read_text(encoding="utf-8")
    retry_workflow = (root / "retry-booking-from-candidate-artifact.yml").read_text(encoding="utf-8")
    assert "default: false" in one_shot
    assert "default: false" in retry_workflow
    retry = (root / "retry-booking-from-candidate-artifact.yml").read_text(encoding="utf-8")
    assert "run-id: ${{ inputs.candidate_run_id }}" in retry


def test_moviodds_manual_refresh_uses_the_core_workflow_cadence_and_never_books():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    manual_workflow = (root / "moviodds-nba-refresh.yml").read_text(encoding="utf-8")
    core_workflow = (root / "therundown-core-refresh.yml").read_text(encoding="utf-8")
    builder_workflow = (root / "continuous-slip-builder.yml").read_text(encoding="utf-8")

    # Exactly one scheduled all-sports MoviOdds request per 15-minute core cycle.
    assert 'cron: "*/15 * * * *"' not in manual_workflow
    assert 'cron: "*/15 * * * *"' in core_workflow
    assert "workflow_dispatch:" in manual_workflow
    assert "group: sports-machine-moviodds-refresh" in manual_workflow
    assert "python moviodds_sync.py" in manual_workflow
    assert '{"NBA":"nba","Euroleague":"euroleague","NCAAB":"ncaa_mens","WNCAAB":"ncaa_womens"}' in manual_workflow
    assert "python push_provider_data.py" in manual_workflow
    assert 'QUOTE_FRESHNESS_MINUTES: "15"' in manual_workflow
    assert "telegram_slip_publisher.py" not in manual_workflow
    assert "ATTEMPT_BOOKING_CODE" not in manual_workflow

    # The core owner refreshes TheRundown and MoviOdds before one shared transfer;
    # the slip builder consumes that data without making a duplicate MoviOdds call.
    assert "MOVIODDS_API_KEY: ${{ secrets.MOVIODDS_API_KEY }}" in core_workflow
    assert "Refresh free MoviOdds all-sports board before proposal generation" in core_workflow
    assert "steps.sync.outputs.has_data == 'true' || steps.moviodds.outputs.has_data == 'true'" in core_workflow
    assert "python push_provider_data.py" in core_workflow
    assert "Refresh free MoviOdds all-sports" not in builder_workflow


def test_manual_booking_runs_publish_one_code_and_schedule_stays_single_message():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    provider = (root / "provider-sync.yml").read_text(encoding="utf-8")
    one_shot = (root / "one-shot-booking-code.yml").read_text(encoding="utf-8")
    assert 'MAX_BOOKING_CODE_ATTEMPTS_PER_RUN: "1"' in provider
    assert 'MAX_TELEGRAM_MESSAGES_PER_RUN: "1"' in one_shot


def test_booking_code_workflows_limit_one_attempt_per_run():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    for filename in (
        "provider-sync.yml",
        "continuous-slip-builder.yml",
        "one-shot-booking-code.yml",
        "retry-booking-from-candidate-artifact.yml",
    ):
        workflow = (root / filename).read_text(encoding="utf-8")
        assert 'MAX_BOOKING_CODE_ATTEMPTS_PER_RUN: "1"' in workflow
        expected_message_limit = "10" if filename == "continuous-slip-builder.yml" else "1"
        assert f'MAX_TELEGRAM_MESSAGES_PER_RUN: "{expected_message_limit}"' in workflow
