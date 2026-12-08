import sqlite3

import pytest

from slip_proposal_store import (
    connect,
    create_proposal,
    get_proposal,
    record_decision,
    revise_proposal,
    verify_proposal_snapshot,
)


def _payload(candidate_id="candidate-1"):
    return {
        "mode": "combine",
        "approval_required": True,
        "automated_bet_placement": False,
        "proposals": {
            "combine": {
                "status": "proposed",
                "generated_count": 1,
                "slips": [{
                    "candidate_ids": [candidate_id],
                    "status": "proposed",
                    "user_approval_required": True,
                }],
            }
        },
    }


def _objective():
    return {"mode": "combine", "slip_count": 1, "min_legs": 1, "max_legs": 2}


def _create(connection):
    return create_proposal(
        connection,
        _payload(),
        _objective(),
        optimizer_version="optimizer-v1",
        created_at="2026-12-08T18:00:00Z",
        proposal_id="proposal-1",
    )


def test_create_and_verify_immutable_proposal_snapshot(tmp_path):
    connection = connect(tmp_path / "slips.sqlite3")
    try:
        created = _create(connection)
        proposal = get_proposal(connection, "proposal-1")
        assert created["version"] == 1
        assert proposal["status"] == "proposed"
        assert proposal["payload"] == _payload()
        assert verify_proposal_snapshot(connection, "proposal-1")["valid"] is True
    finally:
        connection.close()


def test_approval_and_rejection_are_append_only_decisions(tmp_path):
    connection = connect(tmp_path / "slips.sqlite3")
    try:
        _create(connection)
        approved = record_decision(
            connection, "proposal-1", 1, "approved",
            acted_at="2026-12-08T18:01:00Z", reason="Reviewed",
        )
        assert approved["status"] == "approved"
        with pytest.raises(ValueError, match="already has a decision"):
            record_decision(
                connection, "proposal-1", 1, "rejected",
                acted_at="2026-12-08T18:02:00Z",
            )
    finally:
        connection.close()


def test_revision_supersedes_old_version_and_requires_fresh_approval(tmp_path):
    connection = connect(tmp_path / "slips.sqlite3")
    try:
        _create(connection)
        record_decision(
            connection, "proposal-1", 1, "approved",
            acted_at="2026-12-08T18:01:00Z",
        )
        revised = revise_proposal(
            connection, "proposal-1", 1, _payload("candidate-2"), _objective(),
            optimizer_version="optimizer-v2",
            revised_at="2026-12-08T18:02:00Z",
            reason="User changed a selection",
        )
        old = get_proposal(connection, "proposal-1", 1)
        latest = get_proposal(connection, "proposal-1")
        assert revised["version"] == 2
        assert old["status"] == "superseded"
        assert latest["status"] == "proposed"
        assert latest["payload"] == _payload("candidate-2")
        with pytest.raises(ValueError, match="latest proposal version"):
            record_decision(
                connection, "proposal-1", 1, "approved",
                acted_at="2026-12-08T18:03:00Z",
            )
    finally:
        connection.close()


def test_store_rejects_proposal_without_explicit_approval_safeguards(tmp_path):
    connection = connect(tmp_path / "slips.sqlite3")
    try:
        payload = _payload()
        payload["automated_bet_placement"] = True
        with pytest.raises(ValueError, match="automated bet placement"):
            create_proposal(
                connection, payload, _objective(),
                optimizer_version="optimizer-v1",
                created_at="2026-12-08T18:00:00Z",
            )
    finally:
        connection.close()


def test_store_requires_timezone_aware_timestamps(tmp_path):
    connection = connect(tmp_path / "slips.sqlite3")
    try:
        with pytest.raises(ValueError, match="timezone"):
            create_proposal(
                connection, _payload(), _objective(),
                optimizer_version="optimizer-v1",
                created_at="2026-12-08T18:00:00",
            )
    finally:
        connection.close()


def test_append_only_triggers_prevent_mutation(tmp_path):
    connection = connect(tmp_path / "slips.sqlite3")
    try:
        _create(connection)
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE slip_proposal_versions SET version = 2 WHERE proposal_id = 'proposal-1'"
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "DELETE FROM slip_proposal_versions WHERE proposal_id = 'proposal-1'"
            )
    finally:
        connection.close()


def test_unknown_proposal_returns_none_and_unknown_hash_is_false(tmp_path):
    connection = connect(tmp_path / "slips.sqlite3")
    try:
        assert get_proposal(connection, "missing") is None
        assert verify_proposal_snapshot(connection, "missing") == {
            "exists": False, "valid": False
        }
    finally:
        connection.close()


def test_decision_history_is_append_only(tmp_path):
    connection = connect(tmp_path / "slips.sqlite3")
    try:
        _create(connection)
        record_decision(
            connection, "proposal-1", 1, "rejected",
            acted_at="2026-12-08T18:01:00Z", reason="Insufficient evidence",
        )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE slip_proposal_decisions SET action = 'approved' WHERE proposal_id = 'proposal-1'"
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "DELETE FROM slip_proposal_decisions WHERE proposal_id = 'proposal-1'"
            )
    finally:
        connection.close()


def test_revision_must_use_latest_version_and_nonempty_reason(tmp_path):
    connection = connect(tmp_path / "slips.sqlite3")
    try:
        _create(connection)
        revise_proposal(
            connection, "proposal-1", 1, _payload("candidate-2"), _objective(),
            optimizer_version="optimizer-v2",
            revised_at="2026-12-08T18:02:00Z",
            reason="First revision",
        )
        with pytest.raises(ValueError, match="latest proposal version"):
            revise_proposal(
                connection, "proposal-1", 1, _payload("candidate-3"), _objective(),
                optimizer_version="optimizer-v3",
                revised_at="2026-12-08T18:03:00Z",
                reason="Stale revision",
            )
        with pytest.raises(ValueError, match="revision reason"):
            revise_proposal(
                connection, "proposal-1", 2, _payload("candidate-3"), _objective(),
                optimizer_version="optimizer-v3",
                revised_at="2026-12-08T18:03:00Z",
                reason="",
            )
    finally:
        connection.close()


def test_store_rejects_empty_optimizer_output(tmp_path):
    connection = connect(tmp_path / "slips.sqlite3")
    try:
        empty = _payload()
        empty["proposals"]["combine"]["slips"] = []
        with pytest.raises(ValueError, match="no qualifying slips"):
            create_proposal(
                connection, empty, _objective(),
                optimizer_version="optimizer-v1",
                created_at="2026-12-08T18:00:00Z",
            )
    finally:
        connection.close()
