"""Quality gates for provider snapshots before persistence."""
from datetime import datetime, timezone


def _parse_timestamp(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed


def assess_snapshot_quality(snapshot, *, now=None, max_quote_age_hours=6):
    """Classify a normalized provider snapshot without claiming source authority."""
    if not isinstance(snapshot, dict):
        raise ValueError("snapshot must be an object")
    now = now or datetime.now(timezone.utc)
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if isinstance(max_quote_age_hours, bool) or not isinstance(max_quote_age_hours, (int, float)) or max_quote_age_hours <= 0:
        raise ValueError("max_quote_age_hours must be positive")

    events = snapshot.get("events")
    quotes = snapshot.get("quotes")
    if not isinstance(events, list) or not isinstance(quotes, list):
        raise ValueError("snapshot events and quotes must be lists")

    flags = []
    if not events:
        return {"status": "REJECT", "flags": ["NO_EVENTS"], "event_count": 0, "quote_count": len(quotes)}
    event_ids = [str(item.get("event_id", "")) for item in events if isinstance(item, dict)]
    if len(event_ids) != len(events) or any(not item for item in event_ids):
        return {"status": "REJECT", "flags": ["MALFORMED_EVENT"], "event_count": len(events), "quote_count": len(quotes)}
    if len(set(event_ids)) != len(event_ids):
        flags.append("DUPLICATE_EVENT_IDS")
    event_by_id = {
        item["event_id"]: item for item in events
        if isinstance(item, dict) and item.get("event_id")
    }
    known_ids = set(event_by_id)
    for quote in quotes:
        if not isinstance(quote, dict) or str(quote.get("event_id", "")) not in known_ids:
            return {"status": "REJECT", "flags": ["ORPHAN_QUOTE"], "event_count": len(events), "quote_count": len(quotes)}
        event = event_by_id[str(quote["event_id"])]
        if (
            quote.get("competition_id") != event.get("competition_id")
            or quote.get("sport") != event.get("sport")
        ):
            return {
                "status": "REJECT",
                "flags": ["QUOTE_EVENT_MISMATCH"],
                "event_count": len(events),
                "quote_count": len(quotes),
            }

    if not quotes:
        flags.append("NO_QUOTES")
    stale_count = 0
    future_count = 0
    for quote in quotes:
        captured = _parse_timestamp(quote.get("captured_at"), "captured_at")
        age_hours = (now - captured).total_seconds() / 3600
        if age_hours < -5 / 60:
            future_count += 1
        elif age_hours > max_quote_age_hours:
            stale_count += 1
    if future_count:
        return {"status": "REJECT", "flags": ["FUTURE_QUOTE_TIMESTAMP"], "event_count": len(events), "quote_count": len(quotes)}
    if stale_count:
        flags.append("STALE_QUOTES")

    status = "REVIEW" if flags else "ACCEPT"
    return {
        "status": status,
        "flags": sorted(set(flags)),
        "event_count": len(events),
        "quote_count": len(quotes),
        "stale_quote_count": stale_count,
    }
