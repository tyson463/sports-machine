"""Descriptive odds movement analysis from stored bookmaker observations.

This module compares only like-for-like quotes: same event, market, selection,
bookmaker, and line point. It does not infer sharp money, value, or outcomes.
"""
from collections import defaultdict
from datetime import datetime
import math


def _timestamp(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("captured_at must be a non-empty timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("captured_at must be ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("captured_at must include a timezone")
    return parsed


def summarize_market_movement(quotes):
    """Summarize first-to-last decimal odds movement per comparable quote group."""
    if not isinstance(quotes, list):
        raise ValueError("quotes must be a list")
    groups = defaultdict(list)
    for quote in quotes:
        if not isinstance(quote, dict):
            raise ValueError("each quote must be an object")
        required = ("event_id", "provider", "market", "selection", "odds", "captured_at")
        if any(key not in quote for key in required):
            raise ValueError("quote is missing movement fields")
        try:
            odds = float(quote["odds"])
        except (TypeError, ValueError) as exc:
            raise ValueError("odds must be finite and greater than 1") from exc
        if isinstance(quote["odds"], bool) or not math.isfinite(odds) or odds <= 1:
            raise ValueError("odds must be finite and greater than 1")
        captured = _timestamp(quote["captured_at"])
        bookmaker = quote.get("bookmaker") or ""
        point = quote.get("point")
        key = (
            str(quote["event_id"]),
            str(quote["provider"]),
            str(quote["market"]),
            str(quote["selection"]),
            str(bookmaker),
            "" if point is None else str(point),
        )
        groups[key].append((captured, odds))

    summaries = []
    for (event_id, provider, market, selection, bookmaker, point), observations in sorted(groups.items()):
        observations.sort(key=lambda item: item[0])
        first_time, first_odds = observations[0]
        last_time, last_odds = observations[-1]
        count = len(observations)
        if count < 2 or first_time == last_time:
            direction = "INSUFFICIENT_DATA"
            odds_change_pct = None
            implied_probability_change_pp = None
        else:
            direction = (
                "SHORTENING" if last_odds < first_odds
                else "DRIFTING" if last_odds > first_odds
                else "UNCHANGED"
            )
            odds_change_pct = (last_odds - first_odds) / first_odds * 100
            implied_probability_change_pp = (
                (1 / last_odds) - (1 / first_odds)
            ) * 100
        summaries.append({
            "event_id": event_id,
            "provider": provider,
            "market": market,
            "selection": selection,
            "bookmaker": bookmaker or None,
            "point": point or None,
            "observation_count": count,
            "first_observed_at": first_time.isoformat(),
            "last_observed_at": last_time.isoformat(),
            "first_odds": first_odds,
            "last_odds": last_odds,
            "direction": direction,
            "odds_change_percent": odds_change_pct,
            "raw_implied_probability_change_percentage_points": (
                implied_probability_change_pp
            ),
            "interpretation": (
                "Descriptive price history only; not a prediction or value signal."
            ),
        })
    return summaries
