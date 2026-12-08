"""Evidence provenance and freshness scoring for match information.

Only evidence with a named source and timezone-aware observation timestamp
can receive VERIFIED status. This module does not infer that a claim is true.
"""

from datetime import datetime, timezone
from math import isfinite


VALID_STATUSES = {"verified", "unconfirmed", "missing"}


def _parse_timestamp(value):
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def score_information(evidence, *, now=None):
    """Score a list of evidence dictionaries without upgrading unknown facts.

    Each item: name, status, source, observed_at, max_age_hours, weight.
    Missing or stale evidence scores zero. Unverifiable 'verified' claims are
    downgraded to unconfirmed. Returns an auditable breakdown.
    """
    if not isinstance(evidence, list) or not evidence:
        return {
            "score": 0,
            "classification": "UNKNOWN",
            "verified": [],
            "unconfirmed": [],
            "missing": [],
            "flags": ["No evidence supplied"],
        }

    current = _parse_timestamp(now) if now is not None else datetime.now(timezone.utc)
    if current is None:
        raise ValueError("now must be timezone-aware")

    total_weight = 0.0
    earned = 0.0
    verified, unconfirmed, missing, flags = [], [], [], []

    for index, item in enumerate(evidence):
        if not isinstance(item, dict):
            total_weight += 1.0
            missing.append(f"item_{index}")
            flags.append(f"Evidence item {index} is malformed and counted as missing")
            continue
        name = str(item.get("name") or f"item_{index}")
        try:
            weight = float(item.get("weight", 1.0))
            max_age = float(item.get("max_age_hours", 24.0))
        except (TypeError, ValueError):
            weight, max_age = 1.0, 24.0
            total_weight += weight
            missing.append(name)
            flags.append(f"{name}: invalid scoring configuration; counted as missing")
            continue
        if not isfinite(weight) or not isfinite(max_age) or weight <= 0 or max_age < 0:
            total_weight += 1.0
            missing.append(name)
            flags.append(f"{name}: invalid scoring configuration; counted as missing")
            continue

        total_weight += weight
        status = str(item.get("status", "missing")).lower()
        if status not in VALID_STATUSES:
            status = "unconfirmed"
            flags.append(f"{name}: unknown status treated as unconfirmed")

        observed = _parse_timestamp(item.get("observed_at"))
        source = item.get("source")
        if status == "verified":
            if not isinstance(source, str) or not source.strip() or observed is None:
                status = "unconfirmed"
                flags.append(f"{name}: verification lacks source or timezone-aware timestamp")
            elif (current - observed).total_seconds() < 0:
                status = "unconfirmed"
                flags.append(f"{name}: evidence timestamp is in the future")
            elif (current - observed).total_seconds() > max_age * 3600:
                status = "missing"
                flags.append(f"{name}: evidence is stale")

        if status == "verified":
            earned += weight
            verified.append(name)
        elif status == "unconfirmed":
            earned += weight * 0.5
            unconfirmed.append(name)
        else:
            missing.append(name)

    if total_weight == 0:
        score, classification = 0, "UNKNOWN"
    else:
        score = round(100 * earned / total_weight)
        classification = (
            "HIGH" if score >= 85 else
            "MODERATE" if score >= 65 else
            "LOW"
        )

    return {
        "score": score,
        "classification": classification,
        "verified": verified,
        "unconfirmed": unconfirmed,
        "missing": missing,
        "flags": flags,
    }
