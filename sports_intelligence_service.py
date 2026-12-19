"""Descriptive event-level market intelligence from stored bookmaker quotes.

This service summarizes coverage, best available prices, no-vig market-implied
probabilities and observed price movement. It does not generate predictions or
claim that market consensus is a validated forecasting model.
"""
from collections import defaultdict
from datetime import datetime, timezone
import math
import statistics

from event_identity import _team_key
from market_movement import summarize_market_movement
from sports_data_contracts import validate_event_payload


NO_VIG_MARKETS = {
    "1x2", "moneyline", "match_winner", "fight_winner",
    "both_teams_to_score",
}
TOTAL_MARKETS = {
    "totals", "game_totals", "match_totals", "total_games",
    "quarter_totals", "period_totals", "corners", "cards",
}
NON_EXCLUSIVE_MARKETS = {"double_chance"}
MAX_BOOKMAKER_SNAPSHOT_SPREAD_SECONDS = 15 * 60


def _aware_time(value, field):
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    else:
        raise ValueError(f"{field} must be an ISO-8601 timestamp")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _point(value):
    if value in (None, ""):
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return str(value).strip()
    if not math.isfinite(numeric):
        return None
    return format(numeric, ".8g")


def _selection_key(market, selection, event):
    """Normalize provider-specific outcome labels to one event-relative key."""
    raw = " ".join(str(selection or "").strip().casefold().split())
    if market == "double_chance":
        if raw in {"1x", "1 x", "home or draw"}:
            return "1x"
        if raw in {"12", "1 2", "home or away"}:
            return "12"
        if raw in {"x2", "x 2", "draw or away"}:
            return "x2"
    if market in {"1x2", "moneyline", "match_winner", "fight_winner", "draw_no_bet"}:
        if raw in {"home", "home team", "1", "side a", "player a"}:
            return "home"
        if raw in {"away", "away team", "2", "side b", "player b"}:
            return "away"
        if raw in {"draw", "tie", "x"}:
            return "draw"
        if _team_key(selection) == _team_key(event["participant_a"]):
            return "home"
        if _team_key(selection) == _team_key(event["participant_b"]):
            return "away"
    if market in TOTAL_MARKETS:
        if raw in {"over", "o"} or raw.startswith("over "):
            return "over"
        if raw in {"under", "u"} or raw.startswith("under "):
            return "under"
    if market == "both_teams_to_score":
        if raw in {"yes", "y"}:
            return "yes"
        if raw in {"no", "n"}:
            return "no"
    return raw


def _selection_label(key, quote, event):
    return {
        "home": event["participant_a"],
        "away": event["participant_b"],
        "draw": "Draw",
        "over": "Over",
        "under": "Under",
        "yes": "Yes",
        "no": "No",
        "1x": "1X",
        "12": "12",
        "x2": "X2",
    }.get(key, quote["selection"])


def _safe_no_vig_market(market, point):
    if market in NO_VIG_MARKETS:
        return True
    if market in TOTAL_MARKETS and point is not None:
        try:
            line = float(point)
        except (TypeError, ValueError):
            return False
        # Half-point lines cannot push. Integer totals require a separate
        # push-aware settlement model and are deliberately not normalized here.
        return abs(line * 2 - round(line * 2)) < 1e-8 and abs(line - round(line)) > 1e-8
    return False


def summarize_event_market_intelligence(
    event, quotes, *, now=None, max_age_minutes=15
):
    """Return an explainable, non-predictive market view for one event."""
    normalized_event = validate_event_payload(event)
    if not isinstance(quotes, list):
        raise ValueError("quotes must be a list")
    if (
        not isinstance(max_age_minutes, int)
        or isinstance(max_age_minutes, bool)
        or not 1 <= max_age_minutes <= 1440
    ):
        raise ValueError("max_age_minutes must be an integer between 1 and 1440")
    now = _aware_time(now or datetime.now(timezone.utc), "now")
    cutoff = now.timestamp() - max_age_minutes * 60

    fresh = []
    stale_count = 0
    future_count = 0
    invalid_count = 0
    for raw in quotes:
        if not isinstance(raw, dict):
            invalid_count += 1
            continue
        try:
            if raw.get("event_id") != normalized_event["event_id"]:
                raise ValueError("quote event does not match event")
            if (
                str(raw.get("sport") or "").lower() != normalized_event["sport"]
                or str(raw.get("competition_id") or "").lower()
                != normalized_event["competition_id"]
            ):
                raise ValueError("quote sport or competition does not match event")
            odds = float(raw["odds"])
            if not math.isfinite(odds) or odds <= 1:
                raise ValueError("invalid decimal odds")
            captured = _aware_time(raw["captured_at"], "captured_at")
            if captured.timestamp() > now.timestamp():
                future_count += 1
                continue
            if captured.timestamp() < cutoff:
                stale_count += 1
                continue
            bookmaker = str(raw.get("bookmaker") or "").strip()
            selection = str(raw.get("selection") or "").strip()
            market = str(raw.get("market") or "").strip().lower()
            if not bookmaker or not selection or not market:
                raise ValueError("quote is missing bookmaker, market or selection")
            fresh.append({
                **raw,
                "odds": odds,
                "bookmaker": bookmaker,
                "selection": selection,
                "market": market,
                "point": _point(raw.get("point")),
                "_captured": captured,
            })
        except (KeyError, TypeError, ValueError):
            invalid_count += 1

    grouped = defaultdict(lambda: defaultdict(dict))
    for quote in fresh:
        group_key = (quote["market"], quote["point"])
        bookmaker = quote["bookmaker"]
        selection_key = _selection_key(quote["market"], quote["selection"], normalized_event)
        previous = grouped[group_key][bookmaker].get(selection_key)
        if previous is None or quote["_captured"] > previous["_captured"]:
            grouped[group_key][bookmaker][selection_key] = quote

    markets = []
    for (market, point), books in sorted(
        grouped.items(), key=lambda item: (item[0][0], item[0][1] or "")
    ):
        outcome_names = sorted({
            selection for outcomes in books.values() for selection in outcomes
        })
        expected_counts = {
            "1x2": 3, "double_chance": 3, "moneyline": 2,
            "match_winner": 2, "fight_winner": 2,
            "both_teams_to_score": 2, "draw_no_bet": 2,
        }
        expected_count = expected_counts.get(market)
        market_shape_valid = expected_count is None or len(outcome_names) == expected_count
        complete_books = {}
        for bookmaker, outcomes in books.items():
            if not market_shape_valid or set(outcomes) != set(outcome_names) or len(outcome_names) < 2:
                continue
            stamps = [quote["_captured"] for quote in outcomes.values()]
            if (max(stamps) - min(stamps)).total_seconds() > MAX_BOOKMAKER_SNAPSHOT_SPREAD_SECONDS:
                continue
            complete_books[bookmaker] = outcomes

        consensus = {}
        book_probabilities = {}
        if (
            len(complete_books) >= 2
            and market not in NON_EXCLUSIVE_MARKETS
            and _safe_no_vig_market(market, point)
        ):
            for bookmaker, outcomes in complete_books.items():
                inverse = {name: 1 / quote["odds"] for name, quote in outcomes.items()}
                total = sum(inverse.values())
                if total > 0:
                    book_probabilities[bookmaker] = {
                        name: value / total for name, value in inverse.items()
                    }
            if len(book_probabilities) >= 2:
                consensus = {
                    name: statistics.mean(book[name] for book in book_probabilities.values())
                    for name in outcome_names
                }

        outcome_summaries = []
        for selection in outcome_names:
            offers = [
                outcomes[selection] for outcomes in books.values()
                if selection in outcomes
            ]
            best = max(offers, key=lambda quote: quote["odds"])
            odds_values = [quote["odds"] for quote in offers]
            median_odds = statistics.median(odds_values)

            # Slip selection uses only complete bookmaker snapshots. Keep the
            # best complete price separate from the best raw quote so the
            # intelligence view cannot compare an incomplete price with a
            # probability calculated from complete markets.
            complete_offers = [
                outcomes[selection] for outcomes in complete_books.values()
                if selection in outcomes
            ]
            best_complete = (
                max(complete_offers, key=lambda quote: quote["odds"])
                if complete_offers else None
            )
            reference_books = (
                {
                    bookmaker: probabilities
                    for bookmaker, probabilities in book_probabilities.items()
                    if bookmaker != best_complete["bookmaker"]
                }
                if best_complete is not None and selection in consensus else {}
            )
            reference_probability = (
                statistics.mean(probabilities[selection] for probabilities in reference_books.values())
                if reference_books else None
            )
            reference_edge_percent = (
                (reference_probability * best_complete["odds"] - 1) * 100
                if reference_probability is not None else None
            )
            if len(reference_books) >= 2:
                reference_method = "leave_best_complete_price_bookmaker_out_no_vig_consensus"
            elif len(reference_books) == 1:
                reference_method = "leave_best_complete_price_bookmaker_out_single_book"
            else:
                reference_method = "unavailable"

            outcome_summaries.append({
                "selection": _selection_label(selection, best, normalized_event),
                "best_odds": round(best["odds"], 4),
                "best_price_bookmaker": best["bookmaker"],
                "best_price_provider": best.get("provider"),
                "best_price_is_from_complete_market": best["bookmaker"] in complete_books,
                "bookmakers_offering": len(offers),
                "median_odds": round(median_odds, 4),
                "best_price_vs_median_percent": round(
                    (best["odds"] / median_odds - 1) * 100, 3
                ) if median_odds > 0 else None,
                "complete_bookmakers_offering": len(complete_offers),
                "best_complete_odds": round(best_complete["odds"], 4) if best_complete else None,
                "best_complete_price_bookmaker": best_complete["bookmaker"] if best_complete else None,
                "best_complete_price_provider": best_complete.get("provider") if best_complete else None,
                "market_implied_consensus_probability": round(
                    consensus[selection], 6
                ) if selection in consensus else None,
                "market_reference_probability": round(reference_probability, 6) if reference_probability is not None else None,
                "market_reference_edge_percent": round(reference_edge_percent, 3) if reference_edge_percent is not None else None,
                "market_reference_bookmakers": sorted(reference_books),
                "market_reference_bookmaker_count": len(reference_books),
                "market_reference_edge_method": reference_method,
            })

        # Keep every fresh observation for movement analysis; the per-book
        # map above is intentionally only the latest quote per outcome.
        group_quotes = [
            quote for quote in fresh
            if quote["market"] == market and quote["point"] == point
        ]
        movement_input = [
            {
                "event_id": quote["event_id"],
                "provider": quote.get("provider") or "",
                "market": quote["market"],
                "selection": quote["selection"],
                "odds": quote["odds"],
                "bookmaker": quote["bookmaker"],
                "point": quote["point"],
                "captured_at": quote["captured_at"],
            }
            for quote in group_quotes
        ]
        movement = summarize_market_movement(movement_input)
        complete_count = len(complete_books)
        if complete_count >= 3:
            market_status = "multi_bookmaker_complete"
        elif complete_count == 2:
            market_status = "two_bookmaker_complete"
        elif complete_count == 1:
            market_status = "single_bookmaker_complete"
        else:
            market_status = "incomplete_market"

        latest_capture = max(
            quote["_captured"] for quote in group_quotes
        )
        markets.append({
            "market": market,
            "point": point,
            "status": market_status,
            "bookmaker_count": len(books),
            "complete_bookmaker_count": complete_count,
            "bookmakers": sorted(books),
            "providers": sorted({
                str(quote.get("provider") or "")
                for quote in group_quotes if quote.get("provider")
            }),
            "outcome_count": len(outcome_names),
            "quote_count": len(group_quotes),
            "latest_quote_at": latest_capture.isoformat(),
            "outcomes": outcome_summaries,
            "price_movement": movement,
            "probability_note": (
                "No-vig bookmaker-implied consensus only; not an independent "
                "prediction or validated probability."
                if consensus else
                "Consensus probability unavailable: insufficient complete "
                "independent books or market settlement is not safely normalized."
            ),
        })

    event_start = _aware_time(normalized_event["start_time"], "start_time")
    return {
        "event": {
            "event_id": normalized_event["event_id"],
            "sport": normalized_event["sport"],
            "competition_id": normalized_event["competition_id"],
            "start_time": normalized_event["start_time"],
            "status": normalized_event["status"],
            "participant_a": normalized_event["participant_a"],
            "participant_b": normalized_event["participant_b"],
        },
        "generated_at": now.isoformat(),
        "analysis_status": "market_data_available" if markets else "insufficient_fresh_market_data",
        "data_quality": {
            "max_quote_age_minutes": max_age_minutes,
            "fresh_quote_count": len(fresh),
            "stale_quote_count": stale_count,
            "future_quote_count": future_count,
            "invalid_quote_count": invalid_count,
            "market_count": len(markets),
        },
        "markets": markets,
        "prediction": {
            "status": "unavailable_unvalidated",
            "reason": "No validated sport/competition/market model is registered for this event.",
        },
        "warning": (
            "Descriptive market intelligence only. Best-price comparisons and "
            "bookmaker-implied probabilities are not independent predictions "
            "or guarantees of value."
        ),
    }
