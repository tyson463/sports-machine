"""Evidence-gated multi-sport slip ledger.

The ledger records immutable proposed legs and append-only settlement observations.
Provider-specific adapters must map authoritative event results to selection outcomes;
this module deliberately does not guess market settlement rules.
"""
import hashlib
import json
from datetime import datetime


LEG_OUTCOMES = {"won", "lost", "void"}


def _iso_timestamp(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be an ISO 8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError(f"{field} must be an ISO 8601 timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.isoformat()


def initialize_slip_ledger(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS settled_slips (
            slip_id TEXT PRIMARY KEY,
            generated_at TEXT NOT NULL,
            source_snapshot_id TEXT NOT NULL,
            original_payload_json TEXT NOT NULL
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS settled_slip_legs (
            leg_id TEXT PRIMARY KEY,
            slip_id TEXT NOT NULL,
            leg_number INTEGER NOT NULL,
            event_id TEXT NOT NULL,
            sport TEXT NOT NULL,
            competition TEXT NOT NULL,
            kickoff TEXT NOT NULL,
            market TEXT NOT NULL,
            selection TEXT NOT NULL,
            odds REAL NOT NULL,
            original_leg_json TEXT NOT NULL,
            UNIQUE(slip_id, leg_number)
        )
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_slip_legs_event
        ON settled_slip_legs(event_id)
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS slip_leg_result_observations (
            observation_id TEXT PRIMARY KEY,
            leg_id TEXT NOT NULL,
            outcome TEXT NOT NULL,
            source TEXT NOT NULL,
            source_url TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            evidence_reference TEXT NOT NULL
        )
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_leg_result_observations_leg
        ON slip_leg_result_observations(leg_id, observed_at)
    """)
    connection.commit()


def record_proposed_slip(connection, *, slip_id, source_snapshot_id,
                         generated_at, slip):
    """Record one immutable slip and its exact priced legs; exact replays are safe."""
    initialize_slip_ledger(connection)
    if not isinstance(slip_id, str) or not slip_id.strip():
        raise ValueError("slip_id is required")
    if not isinstance(source_snapshot_id, str) or not source_snapshot_id.strip():
        raise ValueError("source_snapshot_id is required")
    generated_at = _iso_timestamp(generated_at, "generated_at")
    if not isinstance(slip, dict) or not isinstance(slip.get("legs"), list) or not slip["legs"]:
        raise ValueError("slip must contain at least one leg")
    encoded_slip = json.dumps(slip, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    existing = connection.execute(
        "SELECT generated_at, source_snapshot_id, original_payload_json "
        "FROM settled_slips WHERE slip_id = ?",
        (slip_id,),
    ).fetchone()
    if existing:
        if (existing["generated_at"] != generated_at
                or existing["source_snapshot_id"] != source_snapshot_id
                or existing["original_payload_json"] != encoded_slip):
            raise ValueError("slip_id already exists with different immutable content")
        return {"slip_id": slip_id, "inserted": False, "leg_count": len(slip["legs"])}

    normalized_legs = []
    for index, leg in enumerate(slip["legs"], 1):
        if not isinstance(leg, dict):
            raise ValueError("each leg must be an object")
        event_id = str(leg.get("event_id") or "").strip()
        sport = str(leg.get("sport") or "").strip().lower()
        market = str(leg.get("market") or "").strip().lower()
        selection = str(leg.get("selection") or "").strip()
        competition = str(leg.get("competition") or leg.get("competition_id") or "").strip()
        kickoff = _iso_timestamp(leg.get("kickoff") or leg.get("start_time"), "leg kickoff")
        odds = leg.get("odds")
        if not all((event_id, sport, market, selection, competition)):
            raise ValueError("each leg requires event_id, sport, competition, market and selection")
        if isinstance(odds, bool) or not isinstance(odds, (int, float)) or odds <= 1:
            raise ValueError("each leg requires decimal odds greater than 1")
        normalized_legs.append((index, leg, event_id, sport, competition, kickoff, market, selection, float(odds)))

    connection.execute(
        "INSERT INTO settled_slips (slip_id, generated_at, source_snapshot_id, original_payload_json) VALUES (?, ?, ?, ?)",
        (slip_id, generated_at, source_snapshot_id, encoded_slip),
    )
    for index, leg, event_id, sport, competition, kickoff, market, selection, odds in normalized_legs:
        leg_id = hashlib.sha256(f"{slip_id}:{index}".encode("utf-8")).hexdigest()
        connection.execute("""
            INSERT INTO settled_slip_legs
            (leg_id, slip_id, leg_number, event_id, sport, competition, kickoff,
             market, selection, odds, original_leg_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            leg_id, slip_id, index, event_id, sport, competition, kickoff,
            market, selection, odds,
            json.dumps(leg, sort_keys=True, separators=(",", ":"), ensure_ascii=False),
        ))
    connection.commit()
    return {"slip_id": slip_id, "inserted": True, "leg_count": len(normalized_legs)}


def record_leg_result_observation(connection, *, leg_id, outcome, source,
                                  source_url, observed_at, evidence_reference,
                                  verified=False):
    """Append a result only when an adapter/operator explicitly attests evidence."""
    initialize_slip_ledger(connection)
    if verified is not True:
        raise ValueError("unverified result evidence cannot enter the settlement ledger")
    if outcome not in LEG_OUTCOMES:
        raise ValueError("outcome must be won, lost or void")
    if not all(isinstance(value, str) and value.strip() for value in
               (leg_id, source, source_url, evidence_reference)):
        raise ValueError("leg_id, source, source_url and evidence_reference are required")
    observed_at = _iso_timestamp(observed_at, "observed_at")
    leg = connection.execute(
        "SELECT leg_id FROM settled_slip_legs WHERE leg_id = ?", (leg_id,)
    ).fetchone()
    if leg is None:
        raise ValueError("unknown leg_id")
    identity = json.dumps(
        [leg_id, outcome, source.strip(), source_url.strip(), observed_at, evidence_reference.strip()],
        separators=(",", ":"),
    )
    observation_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    cursor = connection.execute("""
        INSERT OR IGNORE INTO slip_leg_result_observations
        (observation_id, leg_id, outcome, source, source_url, observed_at, evidence_reference)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (
        observation_id, leg_id, outcome, source.strip(), source_url.strip(),
        observed_at, evidence_reference.strip(),
    ))
    connection.commit()
    return {"observation_id": observation_id, "inserted": cursor.rowcount == 1}


def get_slip_settlement(connection, slip_id):
    """Derive status from all append-only observations; conflicts fail closed."""
    initialize_slip_ledger(connection)
    slip = connection.execute(
        "SELECT slip_id, generated_at, source_snapshot_id FROM settled_slips WHERE slip_id = ?",
        (slip_id,),
    ).fetchone()
    if slip is None:
        return None
    legs = connection.execute("""
        SELECT leg_id, leg_number, event_id, sport, competition, kickoff, market,
               selection, odds
        FROM settled_slip_legs WHERE slip_id = ? ORDER BY leg_number
    """, (slip_id,)).fetchall()
    statuses = []
    for leg in legs:
        rows = connection.execute("""
            SELECT outcome, source, source_url, observed_at, evidence_reference
            FROM slip_leg_result_observations
            WHERE leg_id = ? ORDER BY observed_at, observation_id
        """, (leg["leg_id"],)).fetchall()
        outcomes = {row["outcome"] for row in rows}
        if len(outcomes) > 1:
            status = "DISPUTED"
        elif not outcomes:
            status = "PENDING"
        else:
            status = next(iter(outcomes)).upper()
        statuses.append({
            "leg_id": leg["leg_id"],
            "leg_number": leg["leg_number"],
            "event_id": leg["event_id"],
            "sport": leg["sport"],
            "market": leg["market"],
            "selection": leg["selection"],
            "odds": leg["odds"],
            "status": status,
            "observations": len(rows),
            "sources": sorted({row["source"] for row in rows}),
        })

    leg_statuses = {item["status"] for item in statuses}
    if "DISPUTED" in leg_statuses:
        slip_status = "DISPUTED"
    elif "LOST" in leg_statuses:
        slip_status = "LOST"
    elif "PENDING" in leg_statuses:
        slip_status = "PENDING"
    elif "VOID" in leg_statuses:
        slip_status = "VOID_REVIEW"
    elif leg_statuses == {"WON"}:
        slip_status = "WON"
    else:
        slip_status = "PENDING"
    return {
        "slip_id": slip["slip_id"],
        "generated_at": slip["generated_at"],
        "source_snapshot_id": slip["source_snapshot_id"],
        "status": slip_status,
        "leg_count": len(statuses),
        "won_legs": sum(item["status"] == "WON" for item in statuses),
        "lost_legs": sum(item["status"] == "LOST" for item in statuses),
        "pending_legs": sum(item["status"] == "PENDING" for item in statuses),
        "disputed_legs": sum(item["status"] == "DISPUTED" for item in statuses),
        "void_legs": sum(item["status"] == "VOID" for item in statuses),
        "legs": statuses,
        "settlement_policy": "all legs require verified outcomes; conflicts are disputed; void requires bookmaker-policy review",
    }


def slip_ledger_report(connection):
    """Return settled-only counts; pending, disputed and void-review are not wins."""
    initialize_slip_ledger(connection)
    rows = connection.execute(
        "SELECT slip_id FROM settled_slips ORDER BY generated_at, slip_id"
    ).fetchall()
    counts = {"WON": 0, "LOST": 0, "PENDING": 0, "DISPUTED": 0, "VOID_REVIEW": 0}
    for row in rows:
        status = get_slip_settlement(connection, row["slip_id"])["status"]
        counts[status] = counts.get(status, 0) + 1
    settled = counts["WON"] + counts["LOST"]
    return {
        "slips_recorded": len(rows),
        "won": counts["WON"],
        "lost": counts["LOST"],
        "pending": counts["PENDING"],
        "disputed": counts["DISPUTED"],
        "void_review": counts["VOID_REVIEW"],
        "settled": settled,
        "win_rate": counts["WON"] / settled if settled else None,
        "note": "Only fully verified WON and LOST slips enter the settled win-rate denominator; this report does not imply profitability.",
    }
