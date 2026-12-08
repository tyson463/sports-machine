"""Build traceable market candidates from verified events and stored quotes.

This is an eligibility adapter, not a prediction model. It never invents
probabilities: only explicitly supplied, validated model estimates qualify.
"""
from datetime import datetime, timezone
import hashlib
import json
import math

from sports_data_contracts import validate_event_payload, validate_market_quote
from market_model_registry import get_validated_market_model


def _point_key(value):
    if value is None:
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return str(value).strip().casefold()
    if not math.isfinite(numeric):
        raise ValueError("model estimate point must be finite")
    return format(numeric, ".12g")


def build_market_candidates(
    event, quotes, *, model_estimates=None, now=None, max_age_seconds=300
):
    """Normalize quotes for one event and explain why each is eligible/excluded."""
    normalized_event = validate_event_payload(event)
    if not isinstance(quotes, list):
        raise ValueError("quotes must be a list")
    if not isinstance(max_age_seconds, int) or isinstance(max_age_seconds, bool) or max_age_seconds < 1:
        raise ValueError("max_age_seconds must be a positive integer")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must include a timezone")
    now = now.astimezone(timezone.utc)
    kickoff = datetime.fromisoformat(normalized_event["start_time"])
    event_ok = normalized_event["status"] == "scheduled" and kickoff > now
    if model_estimates is None:
        model_estimates = []
    if not isinstance(model_estimates, list):
        raise ValueError("model_estimates must be a list")
    estimate_by_key = {}
    for estimate in model_estimates:
        if not isinstance(estimate, dict):
            raise ValueError("each model estimate must be an object")
        required_estimate_fields = (
            "market", "selection", "model_probability", "model_version"
        )
        if any(key not in estimate for key in required_estimate_fields):
            raise ValueError("model estimate is missing required fields")
        estimate_key = (
            str(estimate["market"]).strip().lower(),
            str(estimate["selection"]).strip(),
            _point_key(estimate.get("point")),
        )
        if estimate_key in estimate_by_key:
            raise ValueError("duplicate model estimate for the same market selection")
        estimate_by_key[estimate_key] = estimate

    results = []

    for raw in quotes:
        quote = validate_market_quote(raw)
        if quote["event_id"] != normalized_event["event_id"]:
            raise ValueError("quote event_id does not match supplied event")
        if quote["competition_id"] != normalized_event["competition_id"] or quote["sport"] != normalized_event["sport"]:
            raise ValueError("quote competition or sport does not match supplied event")

        captured = datetime.fromisoformat(quote["captured_at"]).astimezone(timezone.utc)
        age = (now - captured).total_seconds()
        reasons = []
        if not event_ok:
            reasons.append("event_not_upcoming_scheduled")
        if age < 0:
            reasons.append("quote_timestamp_in_future")
        elif age > max_age_seconds:
            reasons.append("quote_stale")

        estimate_key = (
            quote["market"],
            quote["selection"],
            _point_key(quote["point"]),
        )
        estimate = estimate_by_key.get(estimate_key, {})
        probability = estimate.get("model_probability")
        version = estimate.get("model_version")
        trusted_model = get_validated_market_model(
            version, quote["sport"], quote["competition_id"], quote["market"]
        )
        valid_probability = (
            isinstance(probability, (int, float))
            and not isinstance(probability, bool)
            and math.isfinite(float(probability))
            and 0 < float(probability) < 1
        )
        if not valid_probability:
            reasons.append("validated_model_probability_missing")
        if not isinstance(version, str) or not version.strip():
            reasons.append("model_version_missing")
        if trusted_model is None:
            reasons.append("market_model_not_validated")

        identity = {
            "event_id": quote["event_id"], "market": quote["market"],
            "selection": quote["selection"], "point": quote["point"],
            "provider": quote["provider"], "bookmaker": quote["bookmaker"],
            "captured_at": quote["captured_at"],
        }
        candidate_id = hashlib.sha256(
            json.dumps(identity, sort_keys=True).encode("utf-8")
        ).hexdigest()[:24]
        p = float(probability) if valid_probability else None
        results.append({
            "candidate_id": candidate_id,
            "event_id": quote["event_id"],
            "competition_id": quote["competition_id"],
            "sport": quote["sport"],
            "kickoff": normalized_event["start_time"],
            "participant_a": normalized_event["participant_a"],
            "participant_b": normalized_event["participant_b"],
            "market": quote["market"],
            "selection": quote["selection"],
            "point": quote["point"],
            "provider": quote["provider"],
            "bookmaker": quote["bookmaker"],
            "odds": quote["odds"],
            "captured_at": quote["captured_at"],
            "quote_age_seconds": round(age, 3),
            "model_probability": p,
            "model_version": trusted_model["model_version"] if trusted_model else None,
            "fair_odds": 1 / p if p is not None else None,
            "expected_value": p * quote["odds"] - 1 if p is not None else None,
            "eligibility_status": "eligible" if not reasons else "excluded",
            "exclusion_reasons": reasons,
            "probability_source_status": (
                "validated_model" if p is not None and trusted_model is not None
                else "unavailable_or_unvalidated"
            ),
        })
    return results
