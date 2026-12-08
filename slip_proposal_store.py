"""Append-only versioned storage for human-reviewed slip proposals.

This store records proposals and decisions only. It has no bookmaker or
bet-placement integration.
"""
import hashlib
import json
import os
import sqlite3
import uuid
from datetime import datetime

DEFAULT_DB_PATH = os.getenv("SPORTS_SLIP_DB", "sports_slips.sqlite3")


def _timestamp(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(field + " must be a timezone-aware ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(field + " must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(field + " must include a timezone")
    return parsed.isoformat()


def _canonical(value):
    try:
        return json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("proposal data must be finite JSON-compatible data") from exc


def _validate_proposal(payload, objective):
    if not isinstance(payload, dict):
        raise ValueError("proposal must be an object")
    if not isinstance(objective, dict):
        raise ValueError("objective must be an object")
    if payload.get("approval_required") is not True:
        raise ValueError("proposal must require explicit user approval")
    if payload.get("automated_bet_placement") is not False:
        raise ValueError("automated bet placement must be disabled")
    proposals = payload.get("proposals")
    if not isinstance(proposals, dict):
        raise ValueError("proposal must contain mode-specific proposals")
    slip_count = 0
    for mode_payload in proposals.values():
        if not isinstance(mode_payload, dict):
            raise ValueError("each proposal mode must be an object")
        slips = mode_payload.get("slips")
        if not isinstance(slips, list):
            raise ValueError("each proposal mode must contain a slips list")
        slip_count += len(slips)
    if slip_count < 1:
        raise ValueError("cannot store a proposal with no qualifying slips")
    return _canonical(payload), _canonical(objective)


def _snapshot_hash(payload_json, objective_json, optimizer_version, version, created_at):
    content = _canonical({
        "payload": json.loads(payload_json),
        "objective": json.loads(objective_json),
        "optimizer_version": optimizer_version,
        "version": version,
        "created_at": created_at,
    })
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def connect(path=None):
    connection = sqlite3.connect(path or DEFAULT_DB_PATH)
    connection.row_factory = sqlite3.Row
    initialize(connection)
    return connection


def initialize(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS slip_proposal_versions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            proposal_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            optimizer_version TEXT NOT NULL,
            objective_json TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            snapshot_hash TEXT NOT NULL,
            UNIQUE(proposal_id, version)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS slip_proposal_decisions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            proposal_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            action TEXT NOT NULL CHECK(action IN ('approved', 'rejected', 'superseded')),
            acted_at TEXT NOT NULL,
            reason TEXT
        )
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_slip_proposal_versions
        ON slip_proposal_versions(proposal_id, version)
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_slip_proposal_decisions
        ON slip_proposal_decisions(proposal_id, version, id)
    """)
    connection.execute("""
        CREATE TRIGGER IF NOT EXISTS protect_slip_proposal_versions_update
        BEFORE UPDATE ON slip_proposal_versions
        BEGIN SELECT RAISE(ABORT, 'proposal versions are append-only'); END
    """)
    connection.execute("""
        CREATE TRIGGER IF NOT EXISTS protect_slip_proposal_versions_delete
        BEFORE DELETE ON slip_proposal_versions
        BEGIN SELECT RAISE(ABORT, 'proposal versions are append-only'); END
    """)
    connection.execute("""
        CREATE TRIGGER IF NOT EXISTS protect_slip_proposal_decisions_update
        BEFORE UPDATE ON slip_proposal_decisions
        BEGIN SELECT RAISE(ABORT, 'proposal decisions are append-only'); END
    """)
    connection.execute("""
        CREATE TRIGGER IF NOT EXISTS protect_slip_proposal_decisions_delete
        BEFORE DELETE ON slip_proposal_decisions
        BEGIN SELECT RAISE(ABORT, 'proposal decisions are append-only'); END
    """)
    connection.commit()


def _latest_version(connection, proposal_id):
    row = connection.execute(
        "SELECT MAX(version) AS version FROM slip_proposal_versions WHERE proposal_id = ?",
        (proposal_id,),
    ).fetchone()
    return row["version"] if row and row["version"] is not None else None


def _insert_version(connection, proposal_id, version, payload_json, objective_json,
                    optimizer_version, created_at):
    digest = _snapshot_hash(
        payload_json, objective_json, optimizer_version, version, created_at
    )
    connection.execute("""
        INSERT INTO slip_proposal_versions
        (proposal_id, version, created_at, optimizer_version, objective_json,
         payload_json, snapshot_hash)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (
        proposal_id, version, created_at, optimizer_version,
        objective_json, payload_json, digest,
    ))
    return digest


def create_proposal(connection, payload, objective, *, optimizer_version,
                    created_at, proposal_id=None):
    """Append the first immutable version of a generated proposal."""
    if not isinstance(optimizer_version, str) or not optimizer_version.strip():
        raise ValueError("optimizer_version is required")
    timestamp = _timestamp(created_at, "created_at")
    payload_json, objective_json = _validate_proposal(payload, objective)
    proposal_id = str(proposal_id or uuid.uuid4()).strip()
    if not proposal_id:
        raise ValueError("proposal_id is required")
    try:
        digest = _insert_version(
            connection, proposal_id, 1, payload_json, objective_json,
            optimizer_version.strip(), timestamp,
        )
        connection.commit()
    except sqlite3.IntegrityError as exc:
        connection.rollback()
        raise ValueError("proposal_id already exists") from exc
    return {
        "proposal_id": proposal_id,
        "version": 1,
        "status": "proposed",
        "snapshot_hash": digest,
    }


def get_proposal(connection, proposal_id, version=None):
    """Read one immutable proposal version and its append-only decision history."""
    if version is None:
        version = _latest_version(connection, proposal_id)
    if version is None:
        return None
    row = connection.execute("""
        SELECT * FROM slip_proposal_versions
        WHERE proposal_id = ? AND version = ?
    """, (proposal_id, version)).fetchone()
    if row is None:
        return None
    decisions = connection.execute("""
        SELECT action, acted_at, reason FROM slip_proposal_decisions
        WHERE proposal_id = ? AND version = ? ORDER BY id
    """, (proposal_id, version)).fetchall()
    actions = [item["action"] for item in decisions]
    status = (
        "superseded" if "superseded" in actions
        else actions[-1] if actions else "proposed"
    )
    return {
        "proposal_id": row["proposal_id"],
        "version": row["version"],
        "created_at": row["created_at"],
        "optimizer_version": row["optimizer_version"],
        "objective": json.loads(row["objective_json"]),
        "payload": json.loads(row["payload_json"]),
        "snapshot_hash": row["snapshot_hash"],
        "status": status,
        "decisions": [dict(item) for item in decisions],
    }


def verify_proposal_snapshot(connection, proposal_id, version=None):
    """Verify the immutable content hash for one proposal version."""
    proposal = get_proposal(connection, proposal_id, version)
    if proposal is None:
        return {"exists": False, "valid": False}
    payload_json = _canonical(proposal["payload"])
    objective_json = _canonical(proposal["objective"])
    expected = _snapshot_hash(
        payload_json, objective_json, proposal["optimizer_version"],
        proposal["version"], proposal["created_at"],
    )
    return {
        "exists": True,
        "valid": expected == proposal["snapshot_hash"],
        "snapshot_hash": proposal["snapshot_hash"],
    }


def record_decision(connection, proposal_id, version, action, *, acted_at, reason=None):
    """Append an approve/reject decision to the latest proposal version."""
    if action not in {"approved", "rejected"}:
        raise ValueError("action must be approved or rejected")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ValueError("version must be a positive integer")
    timestamp = _timestamp(acted_at, "acted_at")
    latest = _latest_version(connection, proposal_id)
    if latest is None or latest != version:
        raise ValueError("decisions can only apply to the latest proposal version")
    existing = connection.execute("""
        SELECT action FROM slip_proposal_decisions
        WHERE proposal_id = ? AND version = ?
    """, (proposal_id, version)).fetchall()
    if existing:
        raise ValueError("proposal version already has a decision or is superseded")
    if reason is not None and not isinstance(reason, str):
        raise ValueError("reason must be a string")
    connection.execute("""
        INSERT INTO slip_proposal_decisions
        (proposal_id, version, action, acted_at, reason)
        VALUES (?, ?, ?, ?, ?)
    """, (proposal_id, version, action, timestamp, reason))
    connection.commit()
    return get_proposal(connection, proposal_id, version)


def revise_proposal(connection, proposal_id, base_version, payload, objective, *,
                    optimizer_version, revised_at, reason):
    """Supersede the current version and append a fresh approval-required version."""
    if not isinstance(base_version, int) or isinstance(base_version, bool) or base_version < 1:
        raise ValueError("base_version must be a positive integer")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("revision reason is required")
    if not isinstance(optimizer_version, str) or not optimizer_version.strip():
        raise ValueError("optimizer_version is required")
    timestamp = _timestamp(revised_at, "revised_at")
    payload_json, objective_json = _validate_proposal(payload, objective)
    latest = _latest_version(connection, proposal_id)
    if latest is None or latest != base_version:
        raise ValueError("revision must be based on the latest proposal version")
    try:
        connection.execute("""
            INSERT INTO slip_proposal_decisions
            (proposal_id, version, action, acted_at, reason)
            VALUES (?, ?, 'superseded', ?, ?)
        """, (proposal_id, base_version, timestamp, reason.strip()))
        new_version = base_version + 1
        digest = _insert_version(
            connection, proposal_id, new_version, payload_json, objective_json,
            optimizer_version.strip(), timestamp,
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return {
        "proposal_id": proposal_id,
        "version": new_version,
        "status": "proposed",
        "snapshot_hash": digest,
        "supersedes_version": base_version,
    }
