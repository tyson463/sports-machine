"""Persistent rolling queue for verified-code football slip delivery.

The queue is topped up from each fresh generator snapshot, carries valid pending
slips across Nairobi midnight, and never places bets.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import hashlib
import json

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


def _valid_future_slip(slip, now, max_quote_age_minutes=15):
    legs = slip.get("legs") if isinstance(slip, dict) else None
    if not isinstance(legs, list) or len(legs) not in (2, 3):
        return False
    kickoffs = [_parse_time(leg.get("kickoff")) for leg in legs if isinstance(leg, dict)]
    if len(kickoffs) != len(legs):
        return False
    earliest = now + timedelta(minutes=MIN_KICKOFF_BUFFER_MINUTES)
    latest = now + timedelta(hours=MAX_QUEUE_HORIZON_HOURS)
    if not all(value is not None and earliest < value <= latest for value in kickoffs):
        return False
    oldest_allowed = now - timedelta(minutes=max_quote_age_minutes)
    newest_allowed = now + timedelta(minutes=5)
    for leg in legs:
        checked_at = _parse_time(leg.get("price_checked_at") or leg.get("captured_at"))
        if checked_at is None or checked_at < oldest_allowed or checked_at > newest_allowed:
            return False
    return True


def _latest_price_time(slip):
    legs = slip.get("legs") if isinstance(slip, dict) else []
    values = [
        _parse_time(leg.get("price_checked_at") or leg.get("captured_at"))
        for leg in legs if isinstance(leg, dict)
    ]
    valid = [value for value in values if value is not None]
    return min(valid) if valid else None


def prepare_daily_queue(source_path, queue_path, ledger_path, force_rebuild=False, max_quote_age_minutes=15):
    """Incrementally top up today's Nairobi queue and reconcile delivery receipts."""
    if isinstance(max_quote_age_minutes, bool) or not isinstance(max_quote_age_minutes, int) or not 1 <= max_quote_age_minutes <= 1440:
        raise ValueError("max_quote_age_minutes must be between 1 and 1440.")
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
            if isinstance(item, dict) and item.get("status") == "pending" and _valid_future_slip(slip, now, max_quote_age_minutes):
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

    # Reconcile receipts and expire stale pending snapshots before ingesting
    # new proposals. A queue item is not usable once its quote timestamp ages out.
    states = _ledger_states(ledger_path)
    for item in queue["items"]:
        state = states.get(item.get("fingerprint"))
        if state in {"sent", "unknown"} and item.get("status") == "pending":
            item["status"] = state
            item["updated_at"] = now.isoformat()
            dirty = True
        elif item.get("status") == "pending" and not _valid_future_slip(
            item.get("slip"), now, max_quote_age_minutes
        ):
            item["status"] = "expired"
            item["reason"] = "Quote snapshot is stale or fixture is outside the valid future window."
            item["updated_at"] = now.isoformat()
            dirty = True

    source = Path(source_path)
    if source.exists():
        try:
            data = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError("Daily generator output is unreadable; existing queue was preserved.") from error
        slips = data.get("slips", [])
        refresh_slips = data.get("refresh_slips", [])
        if not isinstance(slips, list) or not isinstance(refresh_slips, list):
            raise ValueError("Daily generator output has invalid slips or refresh_slips collections.")
        queue_candidates = slips + refresh_slips
        source_generated_at = data.get("generated_at")
        should_ingest = (
            force_rebuild
            or not queue.get("last_source_generated_at")
            or source_generated_at != queue.get("last_source_generated_at")
        )
        if should_ingest:
            existing = {
                item.get("fingerprint"): item for item in queue["items"]
                if isinstance(item, dict) and item.get("fingerprint")
            }
            added = 0
            refreshed = 0
            rejected = 0
            for slip in queue_candidates:
                try:
                    fingerprint = _fingerprint(slip)
                    if not _valid_future_slip(slip, now, max_quote_age_minutes):
                        rejected += 1
                        continue
                    if fingerprint in states:
                        continue
                    existing_item = existing.get(fingerprint)
                    if existing_item is not None:
                        if existing_item.get("status") in {"sent", "unknown"}:
                            continue
                        old_price_time = _latest_price_time(existing_item.get("slip"))
                        new_price_time = _latest_price_time(slip)
                        should_refresh = (
                            existing_item.get("status") == "expired"
                            or (new_price_time is not None and (
                                old_price_time is None or new_price_time > old_price_time
                            ))
                        )
                        if should_refresh:
                            existing_item.update({
                                "status": "pending",
                                "slip": slip,
                                "added_at": now.isoformat(),
                                "updated_at": now.isoformat(),
                            })
                            existing_item.pop("reason", None)
                            refreshed += 1
                            dirty = True
                        continue
                    new_item = {
                        "fingerprint": fingerprint,
                        "status": "pending",
                        "added_at": now.isoformat(),
                        "slip": slip,
                    }
                    queue["items"].append(new_item)
                    existing[fingerprint] = new_item
                    added += 1
                except (KeyError, TypeError, ValueError):
                    rejected += 1
            if queue.get("generated_at") is None:
                queue["generated_at"] = source_generated_at or now.isoformat()
            queue["last_source_generated_at"] = source_generated_at or now.isoformat()
            queue["last_run_added_count"] = added
            queue["last_run_refreshed_count"] = refreshed
            queue["last_run_rejected_count"] = rejected
            queue["queue_rejected_count"] = rejected
            queue["queue_added_count"] = added
            queue["total_added_count"] = int(queue.get("total_added_count", 0)) + added
            queue["total_refreshed_count"] = int(queue.get("total_refreshed_count", 0)) + refreshed
            queue["generator_candidate_count"] = len(slips)
            queue["generator_refresh_candidate_count"] = len(refresh_slips)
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
