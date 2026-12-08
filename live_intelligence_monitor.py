"""Provenance-aware assessment of externally supplied live match updates.

This module does not fetch or monitor feeds. A provider adapter must supply
events with source identifiers and observation timestamps. Metadata alone
does not prove a source is authoritative; VERIFIED means structurally
traceable and fresh, not independently authenticated.
"""
from datetime import datetime, timezone


CATEGORY_MAX_AGE_HOURS = {
    "lineup": 8,
    "injury": 24,
    "suspension": 72,
    "weather": 6,
    "kickoff": 24,
    "venue": 24,
    "odds": 2,
    "other": 12,
}
CRITICAL_CATEGORIES = {"lineup", "injury", "suspension", "kickoff", "venue"}


def _timestamp(value):
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def normalize_live_event(event, *, now=None):
    """Validate and normalize one provider event; never invent missing metadata."""
    if not isinstance(event, dict):
        raise ValueError("event must be a dictionary")

    required = ("fixture_key", "category", "summary", "source", "observed_at")
    missing = [key for key in required if not event.get(key)]
    if missing:
        raise ValueError("missing required fields: " + ", ".join(missing))

    fixture_key = str(event["fixture_key"]).strip()
    category = str(event["category"]).strip().lower()
    summary = str(event["summary"]).strip()
    source = str(event["source"]).strip()
    observed = _timestamp(event["observed_at"])
    current = _timestamp(now) if now is not None else datetime.now(timezone.utc)
    if not fixture_key or not summary or not source:
        raise ValueError("fixture_key, summary and source must be non-empty")
    if category not in CATEGORY_MAX_AGE_HOURS:
        category = "other"
    if observed is None:
        raise ValueError("observed_at must be timezone-aware")
    if current is None:
        raise ValueError("now must be timezone-aware")
    if observed > current:
        raise ValueError("observed_at cannot be in the future")

    age_hours = (current - observed).total_seconds() / 3600
    max_age = float(event.get("max_age_hours", CATEGORY_MAX_AGE_HOURS[category]))
    if max_age < 0:
        raise ValueError("max_age_hours cannot be negative")

    requested_status = str(event.get("status", "unconfirmed")).lower()
    if requested_status not in {"verified", "unconfirmed"}:
        requested_status = "unconfirmed"
    status = (
        "verified"
        if requested_status == "verified" and age_hours <= max_age
        else "stale" if age_hours > max_age
        else "unconfirmed"
    )
    return {
        "fixture_key": fixture_key,
        "category": category,
        "summary": summary,
        "source": source,
        "observed_at": observed.isoformat(),
        "age_hours": round(age_hours, 3),
        "status": status,
        "critical": category in CRITICAL_CATEGORIES,
        "event_id": str(event.get("event_id") or "").strip() or None,
    }


def assess_live_intelligence(events, fixture_key, *, kickoff_at=None, now=None):
    """Assess supplied updates for one fixture and return auditable alerts."""
    if not isinstance(events, list):
        raise ValueError("events must be a list")
    if not isinstance(fixture_key, str) or not fixture_key.strip():
        raise ValueError("fixture_key must be non-empty")
    current = _timestamp(now) if now is not None else datetime.now(timezone.utc)
    if current is None:
        raise ValueError("now must be timezone-aware")

    kickoff = _timestamp(kickoff_at) if kickoff_at is not None else None
    if kickoff_at is not None and kickoff is None:
        raise ValueError("kickoff_at must be timezone-aware")

    normalized = []
    seen = set()
    for raw in events:
        item = normalize_live_event(raw, now=current)
        if item["fixture_key"] != fixture_key.strip():
            continue
        identity = item["event_id"] or (
            item["category"], item["summary"], item["source"], item["observed_at"]
        )
        if identity in seen:
            continue
        seen.add(identity)
        normalized.append(item)

    alerts = []
    for item in normalized:
        if item["status"] == "stale":
            level = "STALE"
        elif item["status"] == "unconfirmed":
            level = "UNCONFIRMED"
        elif item["critical"]:
            level = "REVIEW"
        else:
            level = "INFO"
        alerts.append({
            "level": level,
            "category": item["category"],
            "message": item["summary"],
            "source": item["source"],
            "observed_at": item["observed_at"],
            "status": item["status"],
        })

    if not normalized:
        alerts.append({
            "level": "NO_DATA",
            "category": "coverage",
            "message": "No live updates supplied for this fixture",
            "source": None,
            "observed_at": None,
            "status": "missing",
        })

    verified_critical = [
        item for item in normalized
        if item["critical"] and item["status"] == "verified"
    ]
    stale_critical = [
        item for item in normalized
        if item["critical"] and item["status"] == "stale"
    ]
    if stale_critical:
        classification = "STALE_CRITICAL_DATA"
    elif verified_critical:
        classification = "REVIEW_REQUIRED"
    elif normalized:
        classification = "UNCONFIRMED_UPDATES"
    else:
        classification = "NO_LIVE_DATA"

    hours_to_kickoff = None
    if kickoff is not None:
        hours_to_kickoff = round((kickoff - current).total_seconds() / 3600, 3)

    return {
        "fixture_key": fixture_key.strip(),
        "classification": classification,
        "event_count": len(normalized),
        "verified_count": sum(x["status"] == "verified" for x in normalized),
        "unconfirmed_count": sum(x["status"] == "unconfirmed" for x in normalized),
        "stale_count": sum(x["status"] == "stale" for x in normalized),
        "hours_to_kickoff": hours_to_kickoff,
        "events": normalized,
        "alerts": alerts,
        "provider_connected": False,
        "monitoring_active": False,
    }
