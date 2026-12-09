"""Provider-neutral validation contracts for multi-sport event and market data.

These functions validate incoming provider payloads; they do not connect to a
provider, authenticate credentials, or claim that a competition is covered.
"""
from datetime import datetime
import math

from sport_market_registry import COMPETITIONS, SPORTS

EVENT_STATUSES = {"scheduled", "live", "finished", "postponed", "cancelled"}
_REQUIRED_EVENT_FIELDS = {
    "event_id", "competition_id", "sport", "start_time", "status",
}


def _aware_datetime(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone offset")
    return parsed


def validate_competition_mapping(mapping):
    """Validate a provider-to-internal competition mapping without storing secrets."""
    if not isinstance(mapping, dict):
        raise ValueError("mapping must be an object")
    required = ("competition_id", "provider", "external_competition_id", "sport", "markets")
    missing = [key for key in required if key not in mapping]
    if missing:
        raise ValueError(f"missing mapping fields: {', '.join(missing)}")

    if any(not isinstance(mapping[key], str) for key in (
        "competition_id", "provider", "external_competition_id", "sport"
    )):
        raise ValueError("competition_id, provider, external_competition_id, and sport must be strings")
    competition_id = mapping["competition_id"].strip().lower()
    competition = COMPETITIONS.get(competition_id)
    if competition is None:
        raise ValueError("unknown competition_id")
    provider = mapping["provider"].strip()
    external_id = mapping["external_competition_id"].strip()
    sport = mapping["sport"].strip().lower()
    if not provider or not external_id:
        raise ValueError("provider and external_competition_id are required")
    if sport != competition["sport"]:
        raise ValueError("mapping sport does not match the registered competition")
    markets = mapping["markets"]
    if (not isinstance(markets, list) or not markets
            or any(not isinstance(item, str) or not item.strip() for item in markets)):
        raise ValueError("markets must be a non-empty list of non-empty strings")
    allowed = set(SPORTS[sport]["markets"])
    normalized_values = [item.strip().lower() for item in markets]
    if len(set(normalized_values)) != len(normalized_values):
        raise ValueError("markets cannot contain duplicates")
    normalized_markets = sorted(normalized_values)
    unsupported = sorted(set(normalized_markets) - allowed)
    if unsupported:
        raise ValueError(f"markets are not supported for {sport}: {', '.join(unsupported)}")
    return {
        "competition_id": competition_id,
        "sport": sport,
        "provider": provider,
        "external_competition_id": external_id,
        "markets": normalized_markets,
        "credentials_included": False,
        "status": "mapping_valid",
    }


def validate_event_payload(event):
    """Normalize a provider event into the platform's common event contract."""
    if not isinstance(event, dict):
        raise ValueError("event must be an object")
    missing = sorted(_REQUIRED_EVENT_FIELDS - set(event))
    if missing:
        raise ValueError(f"missing event fields: {', '.join(missing)}")
    has_raw_participants = (
        "home_or_player_a" in event and "away_or_player_b" in event
    )
    has_normalized_participants = (
        "participant_a" in event and "participant_b" in event
    )
    if not (has_raw_participants or has_normalized_participants):
        raise ValueError("event requires both participant fields")

    if any(not isinstance(event[key], str) for key in (
        "event_id", "competition_id", "sport", "status"
    )):
        raise ValueError("event_id, competition_id, sport, and status must be strings")
    competition_id = event["competition_id"].strip().lower()
    competition = COMPETITIONS.get(competition_id)
    if competition is None:
        raise ValueError("unknown competition_id")
    sport = event["sport"].strip().lower()
    if sport != competition["sport"]:
        raise ValueError("event sport does not match competition")
    event_id = event["event_id"].strip()
    raw_side_a = (
        event["home_or_player_a"] if has_raw_participants else event["participant_a"]
    )
    raw_side_b = (
        event["away_or_player_b"] if has_raw_participants else event["participant_b"]
    )
    if not isinstance(raw_side_a, str) or not isinstance(raw_side_b, str):
        raise ValueError("event participants must be strings")
    side_a = raw_side_a.strip()
    side_b = raw_side_b.strip()
    if not event_id or not side_a or not side_b:
        raise ValueError("event_id and both participants are required")
    if side_a.casefold() == side_b.casefold():
        raise ValueError("event participants must be different")
    status = event["status"].strip().lower()
    if status not in EVENT_STATUSES:
        raise ValueError(f"status must be one of: {', '.join(sorted(EVENT_STATUSES))}")
    start_time = _aware_datetime(event["start_time"], "start_time")
    return {
        "event_id": event_id,
        "competition_id": competition_id,
        "sport": sport,
        "start_time": start_time.isoformat(),
        "participant_a": side_a,
        "participant_b": side_b,
        "status": status,
        "provider": (
            event.get("provider").strip()
            if isinstance(event.get("provider"), str) and event.get("provider").strip()
            else None
        ),
        "source_observed_at": (
            _aware_datetime(event["source_observed_at"], "source_observed_at").isoformat()
            if "source_observed_at" in event and event["source_observed_at"] is not None
            else None
        ),
        "provider_tournament_name": (
            event.get("provider_tournament_name").strip()
            if isinstance(event.get("provider_tournament_name"), str)
            and event.get("provider_tournament_name").strip() else None
        ),
        "provider_category_name": (
            event.get("provider_category_name").strip()
            if isinstance(event.get("provider_category_name"), str)
            and event.get("provider_category_name").strip() else None
        ),
    }


def validate_market_quote(quote):
    """Validate one decimal-odds quote against the registered sport market catalogue."""
    if not isinstance(quote, dict):
        raise ValueError("quote must be an object")
    required = ("event_id", "competition_id", "sport", "market", "selection", "odds", "provider", "captured_at")
    missing = [key for key in required if key not in quote]
    if missing:
        raise ValueError(f"missing quote fields: {', '.join(missing)}")
    if any(not isinstance(quote[key], str) for key in (
        "event_id", "competition_id", "sport", "market", "selection", "provider"
    )):
        raise ValueError("event_id, competition_id, sport, market, selection, and provider must be strings")
    competition_id = quote["competition_id"].strip().lower()
    competition = COMPETITIONS.get(competition_id)
    if competition is None:
        raise ValueError("unknown competition_id")
    sport = quote["sport"].strip().lower()
    if sport != competition["sport"]:
        raise ValueError("quote sport does not match competition")
    market = quote["market"].strip().lower()
    if market not in SPORTS[sport]["markets"]:
        raise ValueError(f"market is not supported for {sport}")
    selection = quote["selection"].strip()
    provider = quote["provider"].strip()
    if not quote["event_id"].strip() or not selection or not provider:
        raise ValueError("event_id, selection, and provider are required")
    try:
        odds = float(quote["odds"])
    except (TypeError, ValueError) as exc:
        raise ValueError("odds must be a finite decimal number greater than 1") from exc
    if isinstance(quote["odds"], bool) or not math.isfinite(odds) or odds <= 1:
        raise ValueError("odds must be a finite decimal number greater than 1")
    captured_at = _aware_datetime(quote["captured_at"], "captured_at")
    bookmaker = quote.get("bookmaker")
    if bookmaker is not None:
        bookmaker = str(bookmaker).strip()
        if not bookmaker:
            raise ValueError("bookmaker cannot be empty when supplied")
    point = quote.get("point")
    if point is not None:
        try:
            point = float(point)
        except (TypeError, ValueError) as exc:
            raise ValueError("point must be a finite number") from exc
        if isinstance(quote["point"], bool) or not math.isfinite(point):
            raise ValueError("point must be a finite number")
    return {
        "event_id": str(quote["event_id"]).strip(),
        "competition_id": competition_id,
        "sport": sport,
        "market": market,
        "selection": selection,
        "odds": odds,
        "provider": provider,
        "bookmaker": bookmaker,
        "point": point,
        "captured_at": captured_at.isoformat(),
        "status": "structurally_valid",
    }
