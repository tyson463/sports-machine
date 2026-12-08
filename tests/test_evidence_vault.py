import sqlite3

import pytest

from evidence_vault import append_snapshot, initialize, verify_chain


def snapshot(home="Arsenal"):
    return {
        "captured_at": "2026-12-08T18:00:00+03:00",
        "fixture": {
            "date": "2026-12-09",
            "home": home,
            "away": "Chelsea",
            "competition": "Premier League",
        },
        "model_version": "test-v1",
        "decision": {
            "pick": "home",
            "probabilities": {"home": 0.5, "draw": 0.25, "away": 0.25},
            "trap_level": "CAUTION",
        },
        "source_evidence": [],
    }


def db():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    initialize(connection)
    return connection


def test_append_creates_verifiable_hash_chain():
    connection = db()
    first = append_snapshot(connection, snapshot())
    second = append_snapshot(connection, snapshot("Liverpool"))
    result = verify_chain(connection)
    assert first["previous_hash"] == "0" * 64
    assert second["previous_hash"] == first["record_hash"]
    assert result == {"valid": True, "verified_records": 2, "failed_id": None}


def test_tampered_payload_is_detected():
    connection = db()
    record = append_snapshot(connection, snapshot())
    connection.execute(
        "UPDATE evidence_snapshots SET payload = ? WHERE id = ?",
        ('{"tampered":true}', record["id"]),
    )
    connection.commit()
    result = verify_chain(connection)
    assert not result["valid"]
    assert result["failed_id"] == record["id"]


def test_missing_required_fields_are_rejected():
    connection = db()
    with pytest.raises(ValueError):
        append_snapshot(connection, {"captured_at": "2026-12-08T18:00:00Z"})


def test_naive_timestamp_is_rejected():
    connection = db()
    value = snapshot()
    value["captured_at"] = "2026-12-08T18:00:00"
    with pytest.raises(ValueError):
        append_snapshot(connection, value)


def test_empty_vault_verifies():
    assert verify_chain(db()) == {
        "valid": True, "verified_records": 0, "failed_id": None
    }


def test_tampered_index_metadata_is_detected():
    connection = db()
    record = append_snapshot(connection, snapshot())
    connection.execute(
        "UPDATE evidence_snapshots SET model_version = ? WHERE id = ?",
        ("tampered-version", record["id"]),
    )
    connection.commit()
    result = verify_chain(connection)
    assert not result["valid"]
    assert result["failed_id"] == record["id"]
