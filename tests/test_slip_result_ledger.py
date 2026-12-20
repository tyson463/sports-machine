import pytest
from datetime import datetime, timezone

from sports_market_store import connect
from slip_result_ledger import (
    get_slip_settlement,
    record_leg_result_observation,
    record_proposed_slip,
    slip_ledger_report,
)


def _slip():
    return {
        "legs": [
            {
                "event_id": "nba-001",
                "sport": "basketball",
                "competition": "NBA",
                "kickoff": "2026-12-14T00:00:00Z",
                "market": "moneyline",
                "selection": "Team A",
                "odds": 1.75,
                "market_consensus_probability": 0.70,
                "probability_source": "unvalidated_market_consensus_proxy",
            },
            {
                "event_id": "atp-002",
                "sport": "tennis",
                "competition": "ATP",
                "kickoff": "2026-12-14T01:00:00Z",
                "market": "match_winner",
                "selection": "Player B",
                "odds": 1.90,
                "market_consensus_probability": 0.65,
                "probability_source": "unvalidated_market_consensus_proxy",
            },
        ]
    }


def _record(connection):
    result = record_proposed_slip(
        connection,
        slip_id="slip-001",
        source_snapshot_id="snapshot-001",
        generated_at="2026-12-13T18:00:00Z",
        slip=_slip(),
    )
    assert result["inserted"] is True
    rows = connection.execute(
        "SELECT leg_id FROM settled_slip_legs WHERE slip_id = ? ORDER BY leg_number",
        ("slip-001",),
    ).fetchall()
    return [row["leg_id"] for row in rows]


def _observe(connection, leg_id, outcome, source="verified-feed", observed_at="2026-12-14T03:00:00Z"):
    return record_leg_result_observation(
        connection,
        leg_id=leg_id,
        outcome=outcome,
        source=source,
        source_url="https://results.example/event",
        observed_at=observed_at,
        evidence_reference="event-final-001",
        verified=True,
    )


def test_slip_is_pending_until_every_leg_has_verified_result(tmp_path):
    connection = connect(tmp_path / "ledger.sqlite3")
    try:
        legs = _record(connection)
        _observe(connection, legs[0], "won")
        status = get_slip_settlement(connection, "slip-001")
        assert status["status"] == "PENDING"
        assert status["won_legs"] == 1
        assert status["pending_legs"] == 1
    finally:
        connection.close()


def test_slip_wins_only_when_every_leg_is_verified_won(tmp_path):
    connection = connect(tmp_path / "ledger-won.sqlite3")
    try:
        legs = _record(connection)
        _observe(connection, legs[0], "won")
        _observe(connection, legs[1], "won")
        assert get_slip_settlement(connection, "slip-001")["status"] == "WON"
        report = slip_ledger_report(connection)
        assert report["won"] == 1
        assert report["settled"] == 1
        assert report["win_rate"] == 1.0
        assert report["gross_return_units"] == pytest.approx(3.325)
        assert report["net_units"] == pytest.approx(2.325)
        assert report["roi_per_unit_stake"] == pytest.approx(2.325)
        assert report["performance_by_leg_count"][0]["leg_count"] == 2
        assert report["performance_by_leg_count"][0]["comparison_status"] == "DESCRIPTIVE_ONLY_NO_SUPERIORITY_CLAIM"
        market = report["performance_by_sport_competition_market"][0]
        assert market["forecast_probability_count"] == 1
        assert market["brier_score"] == pytest.approx(0.09)
    finally:
        connection.close()


def test_any_verified_losing_leg_loses_slip(tmp_path):
    connection = connect(tmp_path / "ledger-lost.sqlite3")
    try:
        legs = _record(connection)
        _observe(connection, legs[0], "lost")
        assert get_slip_settlement(connection, "slip-001")["status"] == "LOST"
    finally:
        connection.close()


def test_conflicting_observations_quarantine_slip_as_disputed(tmp_path):
    connection = connect(tmp_path / "ledger-disputed.sqlite3")
    try:
        legs = _record(connection)
        _observe(connection, legs[0], "won", source="feed-a")
        _observe(connection, legs[0], "lost", source="feed-b", observed_at="2026-12-14T03:05:00Z")
        assert get_slip_settlement(connection, "slip-001")["status"] == "DISPUTED"
        assert slip_ledger_report(connection)["settled"] == 0
    finally:
        connection.close()


def test_unverified_or_unknown_result_cannot_be_recorded(tmp_path):
    connection = connect(tmp_path / "ledger-unverified.sqlite3")
    try:
        legs = _record(connection)
        with pytest.raises(ValueError, match="unverified"):
            record_leg_result_observation(
                connection, leg_id=legs[0], outcome="won", source="feed",
                source_url="https://results.example", observed_at="2026-12-14T03:00:00Z",
                evidence_reference="ref-1", verified=False,
            )
        with pytest.raises(ValueError, match="outcome"):
            _observe(connection, legs[0], "pending")
    finally:
        connection.close()


def test_proposal_is_immutable_and_exact_replay_is_idempotent(tmp_path):
    connection = connect(tmp_path / "ledger-immutable.sqlite3")
    try:
        first = record_proposed_slip(
            connection, slip_id="slip-001", source_snapshot_id="snapshot-001",
            generated_at="2026-12-13T18:00:00Z", slip=_slip(),
        )
        replay = record_proposed_slip(
            connection, slip_id="slip-001", source_snapshot_id="snapshot-001",
            generated_at="2026-12-13T18:00:00Z", slip=_slip(),
        )
        assert first["inserted"] is True
        assert replay["inserted"] is False
        changed = _slip()
        changed["legs"][0]["odds"] = 1.80
        with pytest.raises(ValueError, match="immutable"):
            record_proposed_slip(
                connection, slip_id="slip-001", source_snapshot_id="snapshot-001",
                generated_at="2026-12-13T18:00:00Z", slip=changed,
            )
    finally:
        connection.close()


def test_void_requires_policy_review_and_is_not_a_win(tmp_path):
    connection = connect(tmp_path / "ledger-void.sqlite3")
    try:
        legs = _record(connection)
        _observe(connection, legs[0], "void")
        _observe(connection, legs[1], "won")
        status = get_slip_settlement(connection, "slip-001")
        assert status["status"] == "VOID_REVIEW"
        assert slip_ledger_report(connection)["settled"] == 0
    finally:
        connection.close()



def test_losing_slip_has_negative_one_unit_return_and_pending_legs_are_not_scored(tmp_path):
    connection = connect(tmp_path / "ledger-roi-lost.sqlite3")
    try:
        legs = _record(connection)
        _observe(connection, legs[0], "lost")
        report = slip_ledger_report(connection)
        assert report["settled"] == 1
        assert report["gross_return_units"] == 0
        assert report["net_units"] == -1
        assert report["roi_per_unit_stake"] == -1
        market_rows = report["performance_by_sport_competition_market"]
        assert len(market_rows) == 1
        assert market_rows[0]["settled_legs"] == 1
    finally:
        connection.close()


def test_pending_disputed_and_void_slips_are_excluded_from_roi(tmp_path):
    connection = connect(tmp_path / "ledger-roi-exclusions.sqlite3")
    try:
        legs = _record(connection)
        _observe(connection, legs[0], "void")
        _observe(connection, legs[1], "won")
        report = slip_ledger_report(connection)
        assert report["settled"] == 0
        assert report["roi_per_unit_stake"] is None
        assert report["net_units"] == 0
    finally:
        connection.close()



def test_daily_ten_win_mission_counts_only_won_slips_generated_on_kenya_local_date(tmp_path):
    connection = connect(tmp_path / "ledger-daily-mission.sqlite3")
    try:
        for index in range(10):
            slip_id = f"daily-slip-{index}"
            record_proposed_slip(
                connection,
                slip_id=slip_id,
                source_snapshot_id=f"snapshot-{index}",
                generated_at="2026-12-13T18:00:00Z",
                slip=_slip(),
            )
            leg_rows = connection.execute(
                "SELECT leg_id FROM settled_slip_legs WHERE slip_id = ? ORDER BY leg_number",
                (slip_id,),
            ).fetchall()
            for leg in leg_rows:
                _observe(connection, leg["leg_id"], "won")
        report = slip_ledger_report(
            connection,
            as_of=datetime(2026, 12, 13, 18, 30, tzinfo=timezone.utc),
        )
        mission = report["daily_mission"]
        assert mission["timezone"] == "Africa/Nairobi"
        assert mission["date"] == "2026-12-13"
        assert mission["winning_slips"] == 10
        assert mission["target_met"] is True
        assert mission["target_remaining"] == 0
    finally:
        connection.close()


def test_daily_mission_does_not_count_yesterday_generated_slips(tmp_path):
    connection = connect(tmp_path / "ledger-daily-boundary.sqlite3")
    try:
        legs = _record(connection)
        _observe(connection, legs[0], "won")
        _observe(connection, legs[1], "won")
        report = slip_ledger_report(
            connection,
            as_of=datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc),
        )
        assert report["daily_mission"]["date"] == "2026-12-14"
        assert report["daily_mission"]["winning_slips"] == 0
        assert report["daily_mission"]["target_met"] is False
    finally:
        connection.close()



def test_settled_leg_performance_is_grouped_by_selection_evidence_alignment(tmp_path):
    connection = connect(tmp_path / "ledger-alignment-cohorts.sqlite3")
    try:
        slip = _slip()
        slip["legs"][0]["selection_evidence_alignment"] = {
            "status": "signals_support_selection",
            "use": "diagnostic_only_no_selection_or_eligibility_effect",
        }
        slip["legs"][1]["sport"] = "basketball"
        slip["legs"][1]["competition"] = "NBA"
        slip["legs"][1]["market"] = "moneyline"
        slip["legs"][1]["selection_evidence_alignment"] = {
            "status": "signals_conflict_with_selection",
            "use": "diagnostic_only_no_selection_or_eligibility_effect",
        }
        record_proposed_slip(
            connection,
            slip_id="alignment-cohort-slip",
            source_snapshot_id="alignment-snapshot",
            generated_at="2026-12-13T18:00:00Z",
            slip=slip,
        )
        legs = connection.execute(
            "SELECT leg_id, leg_number FROM settled_slip_legs "
            "WHERE slip_id = ? ORDER BY leg_number",
            ("alignment-cohort-slip",),
        ).fetchall()
        _observe(connection, legs[0]["leg_id"], "won")
        _observe(connection, legs[1]["leg_id"], "lost")

        report = slip_ledger_report(connection)
        cohorts = {
            row["status"]: row
            for row in report["performance_by_selection_evidence_alignment"]
        }
        assert cohorts["signals_support_selection"]["sport"] == "basketball"
        assert cohorts["signals_support_selection"]["market"] == "moneyline"
        assert cohorts["signals_support_selection"]["settled_legs"] == 1
        assert cohorts["signals_support_selection"]["win_rate"] == 1.0
        assert cohorts["signals_support_selection"]["roi_per_unit_stake"] == pytest.approx(0.75)
        assert cohorts["signals_conflict_with_selection"]["settled_legs"] == 1
        assert cohorts["signals_conflict_with_selection"]["win_rate"] == 0.0
        assert cohorts["signals_conflict_with_selection"]["roi_per_unit_stake"] == -1.0
        assert all(
            row["comparison_status"] == "DESCRIPTIVE_ONLY_REQUIRES_LARGER_WALK_FORWARD_SAMPLE"
            for row in cohorts.values()
        )
    finally:
        connection.close()


def test_legacy_settled_legs_are_reported_as_alignment_not_recorded(tmp_path):
    connection = connect(tmp_path / "ledger-alignment-legacy.sqlite3")
    try:
        legs = _record(connection)
        _observe(connection, legs[0], "won")
        _observe(connection, legs[1], "lost")
        report = slip_ledger_report(connection)
        cohorts = report["performance_by_selection_evidence_alignment"]
        assert len(cohorts) == 2
        assert {row["status"] for row in cohorts} == {"not_recorded"}
        assert sum(row["settled_legs"] for row in cohorts) == 2
        assert {row["sport"] for row in cohorts} == {"basketball", "tennis"}
    finally:
        connection.close()
