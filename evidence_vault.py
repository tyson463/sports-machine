"""Append-only, hash-chained decision snapshots for the Evidence Vault."""

import hashlib
import json
import os
import sqlite3
from datetime import datetime


ZERO_HASH = "0" * 64
DEFAULT_PATH = os.environ.get("SPORTS_MACHINE_EVIDENCE_DB", "sports_machine_evidence.sqlite3")


def _canonical(payload):
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _aware_timestamp(value):
    if not isinstance(value, str):
        raise ValueError("captured_at must be an ISO 8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError("captured_at must be a valid ISO 8601 timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("captured_at must include a timezone")
    return parsed.isoformat()


def connect(path=DEFAULT_PATH):
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    initialize(connection)
    return connection


def initialize(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS evidence_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            captured_at TEXT NOT NULL,
            fixture_key TEXT NOT NULL,
            model_version TEXT NOT NULL,
            payload TEXT NOT NULL,
            previous_hash TEXT NOT NULL,
            record_hash TEXT NOT NULL UNIQUE
        )
    """)
    connection.commit()


def append_snapshot(connection, snapshot):
    if not isinstance(snapshot, dict):
        raise ValueError("snapshot must be a dictionary")
    required = ("captured_at", "fixture", "model_version", "decision")
    missing = [key for key in required if key not in snapshot]
    if missing:
        raise ValueError("Missing snapshot fields: " + ", ".join(missing))
    if not isinstance(snapshot["fixture"], dict) or not isinstance(snapshot["decision"], dict):
        raise ValueError("fixture and decision must be dictionaries")
    if not isinstance(snapshot["model_version"], str) or not snapshot["model_version"].strip():
        raise ValueError("model_version is required")

    captured_at = _aware_timestamp(snapshot["captured_at"])
    payload = dict(snapshot)
    payload["captured_at"] = captured_at
    payload_text = _canonical(payload)
    fixture_key = _canonical({
        "date": snapshot["fixture"].get("date"),
        "home": snapshot["fixture"].get("home"),
        "away": snapshot["fixture"].get("away"),
        "competition": snapshot["fixture"].get("competition"),
    })

    last = connection.execute(
        "SELECT record_hash FROM evidence_snapshots ORDER BY id DESC LIMIT 1"
    ).fetchone()
    previous_hash = last["record_hash"] if last else ZERO_HASH
    digest = hashlib.sha256(
        (previous_hash + payload_text).encode("utf-8")
    ).hexdigest()

    cursor = connection.execute(
        """INSERT INTO evidence_snapshots
        (captured_at, fixture_key, model_version, payload, previous_hash, record_hash)
        VALUES (?, ?, ?, ?, ?, ?)""",
        (captured_at, fixture_key, snapshot["model_version"],
         payload_text, previous_hash, digest),
    )
    connection.commit()
    return {"id": cursor.lastrowid, "record_hash": digest, "previous_hash": previous_hash}


def verify_chain(connection):
    rows = connection.execute(
        "SELECT * FROM evidence_snapshots ORDER BY id"
    ).fetchall()
    previous_hash = ZERO_HASH
    for row in rows:
        if row["previous_hash"] != previous_hash:
            return {"valid": False, "verified_records": 0, "failed_id": row["id"]}
        expected = hashlib.sha256(
            (previous_hash + row["payload"]).encode("utf-8")
        ).hexdigest()
        if expected != row["record_hash"]:
            return {"valid": False, "verified_records": 0, "failed_id": row["id"]}
        try:
            payload = json.loads(row["payload"])
            if _aware_timestamp(payload.get("captured_at")) != row["captured_at"]:
                return {"valid": False, "verified_records": 0, "failed_id": row["id"]}
            expected_fixture_key = _canonical({
                "date": payload.get("fixture", {}).get("date"),
                "home": payload.get("fixture", {}).get("home"),
                "away": payload.get("fixture", {}).get("away"),
                "competition": payload.get("fixture", {}).get("competition"),
            })
            if (
                payload.get("model_version") != row["model_version"]
                or expected_fixture_key != row["fixture_key"]
            ):
                return {"valid": False, "verified_records": 0, "failed_id": row["id"]}
        except (ValueError, TypeError, json.JSONDecodeError):
            return {"valid": False, "verified_records": 0, "failed_id": row["id"]}
        previous_hash = row["record_hash"]
    return {"valid": True, "verified_records": len(rows), "failed_id": None}
