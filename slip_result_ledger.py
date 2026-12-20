"""Evidence-gated multi-sport slip ledger.

The ledger records immutable proposed legs and append-only settlement observations.
Provider-specific adapters must map authoritative event results to selection outcomes;
this module deliberately does not guess market settlement rules.
"""
import hashlib
import json
import math
from datetime import datetime
from zoneinfo import ZoneInfo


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
               selection, odds, original_leg_json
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
        original_leg = json.loads(leg["original_leg_json"])
        raw_probability = original_leg.get("market_consensus_probability")
        probability = (
            float(raw_probability)
            if isinstance(raw_probability, (int, float))
            and not isinstance(raw_probability, bool)
            and math.isfinite(float(raw_probability))
            and 0 < float(raw_probability) < 1
            else None
        )
        statuses.append({
            "leg_id": leg["leg_id"],
            "leg_number": leg["leg_number"],
            "event_id": leg["event_id"],
            "sport": leg["sport"],
            "competition": leg["competition"],
            "market": leg["market"],
            "market_consensus_probability": probability,
            "probability_source": original_leg.get("probability_source"),
            "selection_evidence_alignment": (
                original_leg.get("selection_evidence_alignment")
                if isinstance(original_leg.get("selection_evidence_alignment"), dict)
                else None
            ),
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


def slip_ledger_report(connection, *, as_of=None, timezone_name="Africa/Nairobi"):
    """Return settled-only ROI, calibration and a local-day ten-win mission scorecard."""
    initialize_slip_ledger(connection)
    zone = ZoneInfo(timezone_name)
    if as_of is None:
        as_of = datetime.now(zone)
    if not isinstance(as_of, datetime) or as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of must be a timezone-aware datetime")
    mission_date = as_of.astimezone(zone).date()
    rows = connection.execute(
        "SELECT slip_id, generated_at FROM settled_slips ORDER BY generated_at, slip_id"
    ).fetchall()
    counts = {"WON": 0, "LOST": 0, "PENDING": 0, "DISPUTED": 0, "VOID_REVIEW": 0}
    daily_counts = {"WON": 0, "LOST": 0, "PENDING": 0, "DISPUTED": 0, "VOID_REVIEW": 0}
    by_leg_count = {}
    by_market = {}
    by_alignment = {}
    gross_return_units = 0.0
    net_units = 0.0
    for row in rows:
        settlement = get_slip_settlement(connection, row["slip_id"])
        status = settlement["status"]
        counts[status] = counts.get(status, 0) + 1
        generated = datetime.fromisoformat(str(row["generated_at"]).replace("Z", "+00:00"))
        if generated.tzinfo is not None and generated.astimezone(zone).date() == mission_date:
            daily_counts[status] = daily_counts.get(status, 0) + 1
        leg_count = settlement["leg_count"]
        if status in {"WON", "LOST"}:
            gross_return = (
                math.prod(float(leg["odds"]) for leg in settlement["legs"])
                if status == "WON" else 0.0
            )
            net = gross_return - 1.0
            gross_return_units += gross_return
            net_units += net
            bucket = by_leg_count.setdefault(leg_count, {
                "leg_count": leg_count, "won": 0, "lost": 0,
                "settled": 0, "gross_return_units": 0.0, "net_units": 0.0,
            })
            bucket["won" if status == "WON" else "lost"] += 1
            bucket["settled"] += 1
            bucket["gross_return_units"] += gross_return
            bucket["net_units"] += net

        for leg in settlement["legs"]:
            if leg["status"] not in {"WON", "LOST"}:
                continue
            key = (leg["sport"], leg["competition"], leg["market"])
            bucket = by_market.setdefault(key, {
                "sport": key[0], "competition": key[1], "market": key[2],
                "won": 0, "lost": 0, "settled_legs": 0,
                "probability_count": 0, "probability_sum": 0.0,
                "brier_sum": 0.0, "log_loss_sum": 0.0,
            })
            won = leg["status"] == "WON"
            bucket["won" if won else "lost"] += 1
            bucket["settled_legs"] += 1
            probability = leg.get("market_consensus_probability")
            if probability is not None:
                actual = 1.0 if won else 0.0
                bucket["probability_count"] += 1
                bucket["probability_sum"] += probability
                bucket["brier_sum"] += (probability - actual) ** 2
                clipped = min(max(probability, 1e-12), 1 - 1e-12)
                bucket["log_loss_sum"] += (
                    -math.log(clipped) if won else -math.log(1 - clipped)
                )

            alignment = leg.get("selection_evidence_alignment")
            alignment_status = (
                str(alignment.get("status") or "unknown")
                if isinstance(alignment, dict) else "not_recorded"
            )
            alignment_key = (leg["sport"], leg["market"], alignment_status)
            alignment_bucket = by_alignment.setdefault(alignment_key, {
                "sport": leg["sport"],
                "market": leg["market"],
                "status": alignment_status,
                "won": 0,
                "lost": 0,
                "settled_legs": 0,
                "net_units": 0.0,
                "gross_return_units": 0.0,
            })
            alignment_bucket["won" if won else "lost"] += 1
            alignment_bucket["settled_legs"] += 1
            gross_leg_return = float(leg["odds"]) if won else 0.0
            alignment_bucket["gross_return_units"] += gross_leg_return
            alignment_bucket["net_units"] += gross_leg_return - 1.0

    settled = counts["WON"] + counts["LOST"]
    leg_count_report = []
    for bucket in sorted(by_leg_count.values(), key=lambda item: item["leg_count"]):
        sample = bucket["settled"]
        leg_count_report.append({
            **bucket,
            "win_rate": bucket["won"] / sample if sample else None,
            "roi_per_unit_stake": bucket["net_units"] / sample if sample else None,
            "gross_return_units": round(bucket["gross_return_units"], 6),
            "net_units": round(bucket["net_units"], 6),
            "comparison_status": "DESCRIPTIVE_ONLY_NO_SUPERIORITY_CLAIM",
        })

    alignment_report = []
    for bucket in sorted(by_alignment.values(), key=lambda item: item["status"]):
        sample = bucket["settled_legs"]
        alignment_report.append({
            **bucket,
            "win_rate": bucket["won"] / sample if sample else None,
            "roi_per_unit_stake": bucket["net_units"] / sample if sample else None,
            "gross_return_units": round(bucket["gross_return_units"], 6),
            "net_units": round(bucket["net_units"], 6),
            "comparison_status": "DESCRIPTIVE_ONLY_REQUIRES_LARGER_WALK_FORWARD_SAMPLE",
        })

    market_report = []
    for bucket in sorted(by_market.values(), key=lambda item: item["sport"] + "|" + item["competition"] + "|" + item["market"]):
        sample = bucket["settled_legs"]
        probability_count = bucket["probability_count"]
        market_report.append({
            "sport": bucket["sport"],
            "competition": bucket["competition"],
            "market": bucket["market"],
            "won": bucket["won"],
            "lost": bucket["lost"],
            "settled_legs": sample,
            "win_rate": bucket["won"] / sample if sample else None,
            "forecast_probability_count": probability_count,
            "mean_forecast_probability": (
                bucket["probability_sum"] / probability_count if probability_count else None
            ),
            "brier_score": (
                bucket["brier_sum"] / probability_count if probability_count else None
            ),
            "log_loss": (
                bucket["log_loss_sum"] / probability_count if probability_count else None
            ),
            "forecast_note": (
                "Market-consensus proxy, not an independently validated model probability."
            ),
        })

    daily_settled = daily_counts["WON"] + daily_counts["LOST"]
    daily_wins = daily_counts["WON"]
    daily_mission = {
        "mission": "TEN_DAILY_WINS",
        "timezone": timezone_name,
        "date": mission_date.isoformat(),
        "target_winning_slips": 10,
        "winning_slips": daily_wins,
        "losing_slips": daily_counts["LOST"],
        "settled_slips": daily_settled,
        "pending_slips": daily_counts["PENDING"],
        "disputed_slips": daily_counts["DISPUTED"],
        "void_review_slips": daily_counts["VOID_REVIEW"],
        "target_met": daily_wins >= 10,
        "target_remaining": max(0, 10 - daily_wins),
        "win_rate": daily_wins / daily_settled if daily_settled else None,
        "rule": "Count only unique slips generated on this local date and fully settled WON; never weaken selection gates to reach the target.",
    }

    return {
        "slips_recorded": len(rows),
        "daily_mission": daily_mission,
        "won": counts["WON"],
        "lost": counts["LOST"],
        "pending": counts["PENDING"],
        "disputed": counts["DISPUTED"],
        "void_review": counts["VOID_REVIEW"],
        "settled": settled,
        "win_rate": counts["WON"] / settled if settled else None,
        "unit_stake_assumption": 1.0,
        "gross_return_units": round(gross_return_units, 6),
        "net_units": round(net_units, 6),
        "roi_per_unit_stake": net_units / settled if settled else None,
        "performance_by_leg_count": leg_count_report,
        "performance_by_sport_competition_market": market_report,
        "performance_by_selection_evidence_alignment": alignment_report,
        "note": (
            "Only fully verified WON and LOST slips enter slip hit-rate and ROI. "
            "ROI assumes one unit staked per settled slip and uses recorded decimal odds. "
            "Pending, disputed and void-review slips are excluded. Leg-level Brier/log loss "
            "are descriptive diagnostics of stored market-consensus probabilities, not "
            "proof of calibrated forecasts or future profitability."
        ),
    }
