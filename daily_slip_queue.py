"""Persistent daily queue for verified-code football slip delivery.

The queue is generated once per Nairobi calendar day, stored in the repository,
and consumed one slip per scheduled publisher refresh. It never places bets.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import hashlib
import json

from event_identity import canonical_event_id

NAIROBI = ZoneInfo("Africa/Nairobi")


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
    if not isinstance(legs, list) or len(legs) != 3 or slip.get("leg_count") != 3:
        raise ValueError("Only exact three-leg slips can enter the daily queue.")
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
    if len(set(event_ids)) != 3 or len(set(fixture_ids)) != 3:
        raise ValueError("A queued slip must contain three distinct fixtures.")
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
            # Telegram sendMessage is not idempotent. Ambiguous sends are held,
            # never automatically retried.
            states[str(item["fingerprint"])] = "unknown"
    return states


def prepare_daily_queue(source_path, queue_path, ledger_path, force_rebuild=False):
    """Create today's Nairobi-date queue once; reconcile receipts on every run."""
    today = _now().astimezone(NAIROBI).date().isoformat()
    queue_file_exists = Path(queue_path).exists()
    queue = _read_json(queue_path, {
        "version": 1,
        "timezone": "Africa/Nairobi",
        "active_date": today,
        "generated_at": None,
        "items": [],
        "history": [],
    })
    dirty = not queue_file_exists
    if queue.get("version") != 1 or not isinstance(queue.get("items"), list):
        raise ValueError("Daily slip queue schema is invalid; refusing to overwrite it.")

    if queue.get("active_date") != today:
        old = {
            "date": queue.get("active_date"),
            "generated_at": queue.get("generated_at"),
            "items": queue.get("items", []),
        }
        history = list(queue.get("history", []))
        if old.get("date") and old.get("items"):
            history.append(old)
        queue = {
            "version": 1,
            "timezone": "Africa/Nairobi",
            "active_date": today,
            "generated_at": None,
            "items": [],
            "history": history[-7:],
        }
        dirty = True

    source = Path(source_path)
    should_ingest = not queue.get("generated_at") or force_rebuild
    if should_ingest and source.exists():
        try:
            data = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError("Daily generator output is unreadable; existing queue was preserved.") from error
        slips = data.get("slips", [])
        if not isinstance(slips, list):
            raise ValueError("Daily generator output has no valid slips list.")
        existing = {item.get("fingerprint") for item in queue["items"] if isinstance(item, dict)}
        now = _now()
        added = 0
        rejected = 0
        for slip in slips:
            try:
                fingerprint = _fingerprint(slip)
                kickoffs = [_parse_time(leg.get("kickoff")) for leg in slip["legs"]]
                if any(value is None or value <= now + timedelta(minutes=5) for value in kickoffs):
                    rejected += 1
                    continue
                # The daily queue is scoped to the user's Nairobi calendar day.
                if any(value.astimezone(NAIROBI).date().isoformat() != today for value in kickoffs):
                    rejected += 1
                    continue
                if fingerprint in existing:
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
        queue["generated_at"] = data.get("generated_at") or now.isoformat()
        queue["generator_candidate_count"] = len(slips)
        queue["queue_added_count"] = added
        queue["queue_rejected_count"] = rejected
        queue.pop("awaiting_daily_generation", None)
        dirty = True
    elif should_ingest and not source.exists():
        # A midnight refresh can arrive before the daily producer starts.
        # Keep an empty, retryable queue until generator output becomes available.
        if not queue.get("awaiting_daily_generation"):
            queue["awaiting_daily_generation"] = True
            dirty = True

    # Reconcile delivery receipts after every run so a restart cannot resend a slip.
    states = _ledger_states(ledger_path)
    for item in queue["items"]:
        state = states.get(item.get("fingerprint"))
        if state in {"sent", "unknown"} and item.get("status") == "pending":
            item["status"] = state
            item["updated_at"] = _now().isoformat()
            dirty = True
    if dirty:
        queue["updated_at"] = _now().isoformat()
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
