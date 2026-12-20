"""Persistent rolling queue for verified-code football slip delivery.

The queue is topped up from each fresh generator snapshot, carries valid pending
slips across Nairobi midnight, and never places bets.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import hashlib
import json
import math

from event_identity import canonical_event_id

NAIROBI = ZoneInfo("Africa/Nairobi")
MAX_QUEUE_HORIZON_HOURS = 72
MIN_KICKOFF_BUFFER_MINUTES = 5


def _now():
    return datetime.now(timezone.utc)


def _parse_time(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return None
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _fingerprint(slip):
    legs = slip.get("legs")
    if not isinstance(legs, list) or len(legs) not in (2, 3) or slip.get("leg_count") != len(legs):
        raise ValueError("Only two- or three-leg slips can enter the daily queue.")
    fixture_ids = []
    event_ids = []
    for leg in legs:
        event_id = leg.get("event_id")
        if not event_id:
            raise ValueError("A queued leg is missing its event ID.")
        event_ids.append(str(event_id))
        fixture_ids.append(canonical_event_id(
            leg.get("sport") or leg.get("sport_name"),
            leg.get("competition_id") or leg.get("competition"),
            leg.get("participant_a"),
            leg.get("participant_b"),
            leg.get("kickoff"),
        ))
    if len(set(event_ids)) != len(legs) or len(set(fixture_ids)) != len(legs):
        raise ValueError("A queued slip must contain distinct fixtures.")
    encoded = json.dumps(sorted(fixture_ids), separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _read_json(path, default):
    path = Path(path)
    if not path.exists():
        return default
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Persistent queue file is unreadable: {path}") from error
    if not isinstance(value, dict):
        raise ValueError(f"Persistent queue file has an invalid structure: {path}")
    return value


def _write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def _ledger_states(path):
    ledger = _read_json(path, {"version": 1, "published": []})
    published = ledger.get("published", [])
    if not isinstance(published, list):
        raise ValueError("Publication ledger is invalid; refusing queue reconciliation.")
    states = {}
    for item in published:
        if not isinstance(item, dict) or not item.get("fingerprint"):
            continue
        state = str(item.get("delivery_state") or "").lower()
        if state == "sent":
            states[str(item["fingerprint"])] = "sent"
        elif state in {"pending", "unknown"}:
            states[str(item["fingerprint"])] = "unknown"
    return states


MIN_MODEL_PRICE_EDGE = 0.02


def _valid_model_edge_slip(slip):
    """Require every queued leg to clear the independent-model price edge gate."""
    legs = slip.get("legs") if isinstance(slip, dict) else None
    if not isinstance(legs, list) or len(legs) not in (2, 3):
        return False
    for leg in legs:
        if not isinstance(leg, dict):
            return False
        edge = leg.get("model_price_edge")
        if isinstance(edge, bool) or not isinstance(edge, (int, float)):
            return False
        if not math.isfinite(float(edge)) or float(edge) < MIN_MODEL_PRICE_EDGE:
            return False
        if str(leg.get("model_validation_status") or "").lower() != "validated":
            return False
        if leg.get("probability_source") != "independent_model":
            return False
    return True


def _valid_future_slip(slip, now):
    legs = slip.get("legs") if isinstance(slip, dict) else None
    if not isinstance(legs, list) or len(legs) not in (2, 3):
        return False
    kickoffs = [_parse_time(leg.get("kickoff")) for leg in legs if isinstance(leg, dict)]
    if len(kickoffs) != len(legs):
        return False
    earliest = now + timedelta(minutes=MIN_KICKOFF_BUFFER_MINUTES)
    latest = now + timedelta(hours=MAX_QUEUE_HORIZON_HOURS)
    return all(value is not None and earliest < value <= latest for value in kickoffs)


def prepare_daily_queue(source_path, queue_path, ledger_path, force_rebuild=False):
    """Incrementally top up today's Nairobi queue and reconcile delivery receipts."""
    now = _now()
    today = now.astimezone(NAIROBI).date().isoformat()
    queue_file_exists = Path(queue_path).exists()
    queue = _read_json(queue_path, {
        "version": 1,
        "timezone": "Africa/Nairobi",
        "active_date": today,
        "generated_at": None,
        "last_source_generated_at": None,
        "items": [],
        "history": [],
    })
    dirty = not queue_file_exists
    if queue.get("version") != 1 or not isinstance(queue.get("items"), list):
        raise ValueError("Daily slip queue schema is invalid; refusing to overwrite it.")

    if queue.get("active_date") != today:
        old_items = list(queue.get("items", []))
        carry, archived = [], []
        for item in old_items:
            slip = item.get("slip") if isinstance(item, dict) else None
            if (isinstance(item, dict) and item.get("status") == "pending"
                    and _valid_future_slip(slip, now) and _valid_model_edge_slip(slip)):
                carry.append(item)
            else:
                archived.append(item)
        history = list(queue.get("history", []))
        if archived:
            history.append({
                "date": queue.get("active_date"),
                "generated_at": queue.get("generated_at"),
                "items": archived,
            })
        queue = {
            "version": 1,
            "timezone": "Africa/Nairobi",
            "active_date": today,
            "generated_at": queue.get("generated_at"),
            "last_source_generated_at": None,
            "items": carry,
            "history": history[-7:],
        }
        dirty = True

    # Expire pending proposals on every run, not only at Nairobi midnight.
    # This prevents stale kickoff times or failed model-edge gates lingering in
    # today's queue and being presented as current opportunities.
    for item in queue["items"]:
        if not isinstance(item, dict) or item.get("status") != "pending":
            continue
        slip = item.get("slip")
        if not _valid_future_slip(slip, now):
            item["status"] = "expired"
            item["reason"] = "kickoff_expired_or_outside_queue_horizon"
            item["updated_at"] = now.isoformat()
            dirty = True
        elif not _valid_model_edge_slip(slip):
            # A failed price edge is a betting-eligibility change, not proof
            # that the underlying prediction is wrong. Preserve the slip and
            # its evidence without leaving it in the active booking queue.
            item["status"] = "not_bet_eligible"
            item["reason"] = "independent_model_edge_or_validation_gate_failed"
            item["updated_at"] = now.isoformat()
            dirty = True

    # Reconcile receipts before ingesting new proposals, so sent/ambiguous slips
    # can never be reintroduced if they are absent from the queue file.
    states = _ledger_states(ledger_path)
    for item in queue["items"]:
        state = states.get(item.get("fingerprint"))
        if state in {"sent", "unknown"} and item.get("status") == "pending":
            item["status"] = state
            item["updated_at"] = now.isoformat()
            dirty = True

    source = Path(source_path)
    if source.exists():
        try:
            data = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError("Daily generator output is unreadable; existing queue was preserved.") from error
        slips = data.get("slips", [])
        if not isinstance(slips, list):
            raise ValueError("Daily generator output has no valid slips list.")
        source_generated_at = data.get("generated_at")
        should_ingest = (
            force_rebuild
            or not queue.get("last_source_generated_at")
            or source_generated_at != queue.get("last_source_generated_at")
        )
        if should_ingest:
            existing = {
                item.get("fingerprint") for item in queue["items"]
                if isinstance(item, dict)
            }
            added = 0
            rejected = 0
            for slip in slips:
                try:
                    fingerprint = _fingerprint(slip)
                    if not _valid_future_slip(slip, now) or not _valid_model_edge_slip(slip):
                        rejected += 1
                        continue
                    if fingerprint in existing or fingerprint in states:
                        continue
                    queue["items"].append({
                        "fingerprint": fingerprint,
                        "status": "pending",
                        "added_at": now.isoformat(),
                        "slip": slip,
                    })
                    existing.add(fingerprint)
                    added += 1
                except (KeyError, TypeError, ValueError):
                    rejected += 1
            if queue.get("generated_at") is None:
                queue["generated_at"] = source_generated_at or now.isoformat()
            queue["last_source_generated_at"] = source_generated_at or now.isoformat()
            queue["last_run_added_count"] = added
            queue["last_run_rejected_count"] = rejected
            queue["queue_rejected_count"] = rejected
            queue["queue_added_count"] = added
            queue["total_added_count"] = int(queue.get("total_added_count", 0)) + added
            queue["generator_candidate_count"] = len(slips)
            queue.pop("awaiting_daily_generation", None)
            dirty = True
    elif not queue.get("generated_at"):
        # A midnight refresh can arrive before the daily producer starts.
        if not queue.get("awaiting_daily_generation"):
            queue["awaiting_daily_generation"] = True
            dirty = True

    if dirty:
        queue["updated_at"] = now.isoformat()
        _write_json(queue_path, queue)
    return queue


def mark_queue_item(queue_path, fingerprint, status, message_id=None, reason=None):
    if status not in {"sent", "unknown", "expired"}:
        raise ValueError("Unsupported daily queue status.")
    queue = _read_json(queue_path, {})
    if queue.get("version") != 1 or not isinstance(queue.get("items"), list):
        raise ValueError("Daily slip queue is invalid.")
    for item in queue["items"]:
        if item.get("fingerprint") == fingerprint:
            item["status"] = status
            item["updated_at"] = _now().isoformat()
            if message_id is not None:
                item["telegram_message_id"] = message_id
            if reason:
                item["reason"] = str(reason)[:300]
            queue["updated_at"] = _now().isoformat()
            _write_json(queue_path, queue)
            return True
    return False
