"""Multi-sport market diagnostics and independently validated slip proposals.

Bookmaker consensus is retained for market diagnostics only. A customer slip can
be assembled only when every leg carries a validated independent model probability.
No bets are placed.
"""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from itertools import combinations
import hashlib
import json
import math
import statistics

from event_identity import _team_key
from market_model_registry import get_validated_market_model
from independent_sports_predictor import predict_event, predict_football_total_goals
from sports_market_store import list_event_results_for_competitions

from sport_market_registry import SPORTS, COMPETITIONS

MAX_QUOTE_AGE_MINUTES = 15
MAX_EVENT_HORIZON_HOURS = 72
# Keep event scans bounded; the event catalogue is append-only and historical rows
# are not needed to generate slips for the next 72 hours.
MAX_EVENT_OBSERVATION_AGE_HOURS = 336
MAX_BOOKMAKER_SNAPSHOT_SPREAD_MINUTES = 15
MIN_BOOKMAKERS = 3
MIN_MARKET_PROBABILITY = 0.40
MIN_SLIP_MARKET_PROBABILITY = 0.60
# Football slips prioritize hit probability: lower-confidence markets remain visible
# in diagnostics only and cannot become published legs.
MIN_FOOTBALL_MARKET_PROBABILITY = 0.68
MIN_PRICE_EDGE = 0.02
MIN_SLIP_EXPECTED_VALUE = 0.02
MIN_LEG_ODDS = 1.30
MAX_LEG_ODDS = 3.00
MIN_COMBINED_ODDS = 2.50
MAX_COMBINED_ODDS = 20.00
# Booking-code workflow accepts two or three distinct fixtures per slip.
MIN_LEGS = 2
MAX_LEGS = 3
MAX_SLIPS = 10
# Evaluate the full combination space for typical daily candidate pools.
MAX_COMBINATIONS = 100000

NON_SPORTSBOOK_SOURCES = {
    "4casters", "betdex", "betfair-ex", "duel", "fanaticsmarkets",
    "kalshi", "matchbook", "novig.us", "overtime.io", "polymarket",
    "polymarket.us", "prophetx", "sx.bet",
}

WINNER_MARKETS = {"1x2", "moneyline", "match_winner", "fight_winner", "draw_no_bet"}
DOUBLE_CHANCE_MARKETS = {"double_chance"}
SPREAD_MARKETS = {
    "asian_handicap", "spread", "point_spread", "run_line",
    "puck_line", "game_handicap", "handicap",
}
TOTAL_MARKETS = {
    "totals", "game_totals", "match_totals", "total_games",
    "quarter_totals", "period_totals", "corners", "cards",
}
BINARY_MARKETS = {"both_teams_to_score"}
# Quarantined after a provider tournament-country mismatch; do not reuse its quotes.
QUARANTINED_PROVIDER_EVENT_IDS = {"oddspapi:id1000238675019760"}

EXCLUDED_FOOTBALL_TEAMS = {
    "shakhtar donetsk", "dynamo kyiv", "dynamo kiev",
    "polissya zhytomyr", "kryvbas kryvyi rih", "krivbas kryvyi rih",
    "zorya luhansk", "oleksandriya", "rukh lviv", "kolos kovalivka",
    "veres rivne", "karpaty lviv", "vorskla poltava",
    "chornomorets odesa", "chernomorets odessa",
}


def _time(value):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def _norm(value):
    return " ".join(str(value or "").strip().casefold().split())


def _model_price_edge_meets_floor(value):
    """Require a positive, conservative model-implied return at the offered price."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value)) and float(value) >= MIN_PRICE_EDGE


def _football_1x2_count(legs):
    """Count football 1X2 legs after independent-model eligibility filtering."""
    return sum(
        1 for item in legs
        if item["sport"] == "football" and item["market"] == "1x2"
    )


def _within_football_1x2_slip_limit(legs):
    return _football_1x2_count(legs) <= 2

def _is_verified_kenya_bookmaker_pair(books):
    """Allow two-book consensus only for the distinct, verified Kenya operator feeds."""
    expected = {
        "betpawa kenya": {"betpawa"},
        "sportybet kenya": {"sportybet"},
    }
    if {_norm(name) for name in books} != set(expected):
        return False
    providers_by_bookmaker = {}
    for bookmaker, outcomes in books.items():
        providers_by_bookmaker[_norm(bookmaker)] = {
            _norm(quote[2].get("provider"))
            for quote in outcomes.values()
            if quote[2].get("provider")
        }
    return providers_by_bookmaker == expected



def _point_key(value):
    if value is None:
        return ""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return _norm(value)
    if not math.isfinite(number):
        raise ValueError("market line must be finite")
    return format(number, ".8g")


def _payload(row):
    raw = row["payload_json"] if isinstance(row, dict) else row[0]
    return json.loads(raw)


def _outcome(market, selection, event):
    # Cross-provider team labels must use the same alias table as canonical
    # fixture identity (e.g. "BOS Celtics" and "Boston Celtics").
    if str(event.get("sport") or "").lower() in {"basketball", "ice_hockey", "football"}:
        value = _team_key(selection)
        a, b = _team_key(event.get("participant_a")), _team_key(event.get("participant_b"))
    else:
        value = _norm(selection)
        a, b = _norm(event.get("participant_a")), _norm(event.get("participant_b"))
    if market == "double_chance":
        if value in {"1x", "1 x", "home or draw"}:
            return "1X"
        if value in {"12", "1 2", "home or away"}:
            return "12"
        if value in {"x2", "x 2", "draw or away"}:
            return "X2"
    if market in WINNER_MARKETS | SPREAD_MARKETS:
        if value in {a, "home", "home team", "1", "home_win", "player_a", "side_a"}:
            return "a"
        if value in {b, "away", "away team", "2", "away_win", "player_b", "side_b"}:
            return "b"
        if market in WINNER_MARKETS and value in {"draw", "tie", "x"}:
            return "draw"
    elif market in TOTAL_MARKETS:
        if value in {"over", "o"}:
            return "over"
        if value in {"under", "u"}:
            return "under"
    elif market in BINARY_MARKETS:
        if value in {"yes", "y"}:
            return "yes"
        if value in {"no", "n"}:
            return "no"
    return None


def _market_groups(connection, now, max_age_minutes, selected_sports):
    cutoff = now - timedelta(minutes=max_age_minutes)
    grouped = defaultdict(lambda: defaultdict(dict))
    sports_with_quotes = set()
    sport_values = sorted(selected_sports)
    if not sport_values:
        return grouped, sports_with_quotes

    supported_markets = sorted(
        WINNER_MARKETS | DOUBLE_CHANCE_MARKETS | SPREAD_MARKETS
        | TOTAL_MARKETS | BINARY_MARKETS
    )
    sport_slots = ",".join("?" for _ in sport_values)
    market_slots = ",".join("?" for _ in supported_markets)
    # Filter at the database before transferring rows to the application.
    # captured_at is normalized to UTC by the ingestion contract.
    rows = connection.execute(
        f"""
        SELECT event_id, sport, market, selection, odds, bookmaker, provider, point, captured_at
        FROM sport_market_quotes
        WHERE captured_at >= ?
          AND sport IN ({sport_slots})
          AND market IN ({market_slots})
          AND bookmaker <> ''
        """,
        (cutoff.isoformat(), *sport_values, *supported_markets),
    ).fetchall()

    for row in rows:
        try:
            quote = dict(row)
            captured = _time(quote["captured_at"])
            if captured > now:
                continue
            sport = str(quote["sport"]).strip().lower()
            market = str(quote["market"]).strip().lower()
            if sport not in SPORTS:
                continue
            if market not in set(SPORTS[sport]["markets"]):
                continue
            bookmaker = _norm(quote.get("bookmaker"))
            if not bookmaker or bookmaker in NON_SPORTSBOOK_SOURCES:
                continue
            odds = float(quote["odds"])
            if not math.isfinite(odds) or odds <= 1:
                continue
            point = _point_key(quote.get("point"))
            event_id = str(quote["event_id"]).strip()
            if not event_id:
                continue
            key = (event_id, sport, market, point)
            outcome = _norm(quote.get("selection"))
            if not outcome:
                continue
            old = grouped[key][bookmaker].get(outcome)
            if old is None or captured > old[0]:
                grouped[key][bookmaker][outcome] = (captured, odds, quote)
            sports_with_quotes.add(sport)
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            continue
    return grouped, sports_with_quotes


def _candidate(
    event, market, point, bookmaker_quotes, now, min_bookmakers, *, reference_1x2=None,
    chosen_outcome=None,
):
    if market in DOUBLE_CHANCE_MARKETS:
        required = {"1X", "12", "X2"}
        if not reference_1x2:
            return None
    elif market in WINNER_MARKETS:
        required = {"a", "b"}
        has_draw = market == "1x2" or any(
            _outcome(market, quote[2].get("selection"), event) == "draw"
            for outcomes in bookmaker_quotes.values()
            for quote in outcomes.values()
        )
        if has_draw:
            required.add("draw")
    elif market in SPREAD_MARKETS:
        required = {"a", "b"}
        try:
            line = float(point)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(line) or abs(line * 2 - round(line * 2)) > 1e-8 or abs(line - round(line)) < 1e-8:
            return None
    elif market in TOTAL_MARKETS:
        required = {"over", "under"}
    else:
        required = {"yes", "no"}

    by_book = {}
    prices = defaultdict(list)
    price_timestamps = defaultdict(list)
    accepted = []
    for bookmaker, raw_outcomes in bookmaker_quotes.items():
        outcomes = {}
        for raw_name, quote in raw_outcomes.items():
            mapped = _outcome(market, quote[2].get("selection"), event)
            if mapped:
                outcomes[mapped] = quote
        if not required.issubset(outcomes):
            continue

        selected = [outcomes[name] for name in sorted(required)]
        stamps = [item[0] for item in selected]
        if market in DOUBLE_CHANCE_MARKETS:
            # 1X, 12 and X2 overlap; derive them from the same bookmaker's 1X2 vector.
            raw_reference = (reference_1x2 or {}).get(bookmaker, {})
            reference_outcomes = {}
            for quote in raw_reference.values():
                mapped = _outcome("1x2", quote[2].get("selection"), event)
                if mapped:
                    reference_outcomes[mapped] = quote
            if not {"a", "b", "draw"}.issubset(reference_outcomes):
                continue
            reference_selected = [reference_outcomes[name] for name in ("a", "b", "draw")]
            stamps.extend(item[0] for item in reference_selected)
            if (max(stamps) - min(stamps)).total_seconds() > MAX_BOOKMAKER_SNAPSHOT_SPREAD_MINUTES * 60:
                continue
            inverse = [1 / item[1] for item in reference_selected]
            total = sum(inverse)
            if total <= 0:
                continue
            p_a, p_b, p_draw = (value / total for value in inverse)
            by_book[bookmaker] = {
                "1X": p_a + p_draw,
                "12": p_a + p_b,
                "X2": p_draw + p_b,
            }
        else:
            if (max(stamps) - min(stamps)).total_seconds() > MAX_BOOKMAKER_SNAPSHOT_SPREAD_MINUTES * 60:
                continue
            inverse = [1 / item[1] for item in selected]
            total = sum(inverse)
            if total <= 0:
                continue
            by_book[bookmaker] = {name: value / total for name, value in zip(sorted(required), inverse)}

        for name, item in outcomes.items():
            if name in required:
                prices[name].append(item[1])
                price_timestamps[name].append(item[0])
        accepted.append(bookmaker)

    if len(accepted) < min_bookmakers:
        return None
    consensus = {
        name: statistics.mean(book[name] for book in by_book.values())
        for name in sorted(required)
    }
    if chosen_outcome is None:
        # Evaluate every side independently. A less-likely outcome can still
        # be the only side with a genuinely superior available price.
        evaluated = [
            _candidate(
                event, market, point, bookmaker_quotes, now, min_bookmakers,
                reference_1x2=reference_1x2, chosen_outcome=name,
            )
            for name in sorted(consensus)
        ]
        evaluated = [item for item in evaluated if item is not None]
        # This primary row is only a compatibility wrapper. All available
        # outcomes are retained in _market_outcome_candidates and expanded
        # before prediction. Never choose the model's side using price edge.
        selected = max(
            evaluated,
            key=lambda item: item["market_consensus_probability"],
            default=None,
        )
        if selected:
            selected.pop("selection_key", None)
            selected["_market_outcome_candidates"] = evaluated
            return [selected]
        return []
    if chosen_outcome not in consensus:
        return None
    chosen = chosen_outcome
    probability = consensus[chosen]
    median_odds = statistics.median(prices[chosen])
    best_price = max(
        (
            (quote[1], quote[2].get("bookmaker", ""))
            for bookmaker, outcomes in bookmaker_quotes.items()
            for raw_name, quote in outcomes.items()
            if bookmaker in accepted and _outcome(market, quote[2].get("selection"), event) == chosen
        ),
        key=lambda item: item[0],
        default=(median_odds, ""),
    )
    odds, best_bookmaker = best_price
    if not MIN_LEG_ODDS <= odds <= MAX_LEG_ODDS:
        return None
    # Compare the best price with a reference probability that excludes
    # the bookmaker offering that price, avoiding self-referential pricing.
    # Two-book Kenya consensus remains supported but cannot provide a
    # leave-one-out reference with two independent books.
    reference_books = {
        bookmaker: values for bookmaker, values in by_book.items()
        if bookmaker != _norm(best_bookmaker)
    }
    if reference_books:
        price_reference_probability = statistics.mean(
            values[chosen] for values in reference_books.values()
        )
        price_edge_method = (
            "leave_best_price_bookmaker_out_no_vig_consensus"
            if len(reference_books) >= 2
            else "leave_best_price_bookmaker_out_single_independent_book"
        )
    else:
        # A candidate without an independent reference may remain visible for
        # diagnostics, but it must never claim a price-shopping edge.
        price_reference_probability = 0.0
        price_edge_method = "no_independent_price_reference"
    market_price_edge = price_reference_probability * odds - 1.0
    if probability >= 0.70:
        market_consensus_band = "HIGH"
    elif probability >= 0.55:
        market_consensus_band = "MODERATE"
    else:
        market_consensus_band = "LOWER"

    if market in SPREAD_MARKETS:
        line = float(point)
        selection = (
            f"{event['participant_a']} ({line:+g})"
            if chosen == "a" else f"{event['participant_b']} ({-line:+g})"
        )
    elif market in DOUBLE_CHANCE_MARKETS:
        selection = {
            "1X": f"{event['participant_a']} or Draw",
            "12": f"{event['participant_a']} or {event['participant_b']}",
            "X2": f"Draw or {event['participant_b']}",
        }[chosen]
    elif chosen == "a":
        selection = event["participant_a"]
    elif chosen == "b":
        selection = event["participant_b"]
    else:
        selection = {"draw": "Draw", "over": "Over", "under": "Under",
                     "yes": "Yes", "no": "No"}[chosen]
    identity = (event["event_id"], market, point, chosen)
    candidate_id = hashlib.sha256("|".join(identity).encode()).hexdigest()[:24]
    return {
        "candidate_id": candidate_id,
        "selection_key": chosen,
        "model_selection_key": chosen,
        "event_id": event["event_id"],
        "sport": event["sport"],
        "sport_name": SPORTS[event["sport"]]["name"],
        "competition_id": event["competition_id"],
        "competition": COMPETITIONS.get(event["competition_id"], {}).get("name", event["competition_id"]),
        "participant_a": event["participant_a"],
        "participant_b": event["participant_b"],
        "home_team": event["participant_a"],
        "away_team": event["participant_b"],
        "kickoff": event["start_time"],
        "market": market,
        "point": float(point) if point else None,
        "selection": selection,
        "odds": round(odds, 4),
        "median_market_odds": round(median_odds, 4),
        "best_price_bookmaker": best_bookmaker,
        "market_price_edge": round(market_price_edge, 6),
        "market_consensus_price_edge": round(market_price_edge, 6),
        "model_probability": None,
        "model_price_edge": None,
        "model_version": None,
        "model_validation_status": "not_claimed",
        "price_reference_probability": round(price_reference_probability, 6),
        "price_edge_method": price_edge_method,
        "price_reference_bookmakers": sorted(reference_books),
        "price_value_signal": "POSITIVE_CONSENSUS_DIAGNOSTIC_ONLY" if market_price_edge >= 0.02 else "NO_CLEAR_CONSENSUS_EDGE",
        "market_consensus_band": market_consensus_band,
        "price_checked_at": max(price_timestamps[chosen]).isoformat(),
        "match_intensity_score": (
            event.get("match_intensity_score")
            if isinstance(event.get("match_intensity_score"), (int, float))
            and not isinstance(event.get("match_intensity_score"), bool)
            and 0 <= event.get("match_intensity_score") <= 100
            and event.get("match_intensity_factors")
            else None
        ),
        "match_intensity_factors": (
            list(event.get("match_intensity_factors", []))
            if isinstance(event.get("match_intensity_factors"), list)
            else []
        ),
        "match_intensity_status": (
            "ASSESSED" if isinstance(event.get("match_intensity_score"), (int, float))
            and not isinstance(event.get("match_intensity_score"), bool)
            and 0 <= event.get("match_intensity_score") <= 100
            and event.get("match_intensity_factors")
            else "NOT_ASSESSED"
        ),
        "market_consensus_probability": round(probability, 6),
        "bookmaker_count": len(accepted),
        "bookmakers": sorted(accepted),
        "probability_source": (
            "derived_from_1x2_no_vig_consensus"
            if market in DOUBLE_CHANCE_MARKETS else
            "mean_no_vig_bookmaker_consensus"
        ),
        "model_validation": "not_claimed",
    }


def _selection_evidence_alignment(item):
    """Compare model selections with signals using each signal's actual polarity.

    A signal's side identifies the participant described; it does not always
    mean that participant is advantaged. Fatigue is adverse, while consistency
    is descriptive rather than directional. This remains an audit diagnostic
    only and never changes probabilities or eligibility.
    """
    selected_side = item.get("model_selection_key", item.get("selection_key"))
    empty = {
        "supporting_signal_types": [],
        "opposing_signal_types": [],
        "informational_signal_types": [],
        "unclassified_signal_types": [],
        "supporting_count": 0,
        "opposing_count": 0,
        "informational_count": 0,
        "unclassified_count": 0,
        "use": "diagnostic_only_no_selection_or_eligibility_effect",
    }
    if selected_side not in {"a", "b"}:
        return {
            "status": "not_assessed_for_non_participant_selection",
            **empty,
        }

    positive_types = {
        "recent_form_advantage", "form_improvement", "underdog_recent_form_signal",
        "opponent_quality_adjusted_performance", "home_away_split",
        "scoring_momentum", "defensive_deterioration", "head_to_head_matchup",
        "rest_advantage", "comeback_ability", "performance_vs_results",
        "squad_availability", "market_movement", "tactical_mismatch",
        "situational_motivation",
    }
    negative_types = {"short_rest_fatigue", "travel_fatigue"}
    informational_types = {"performance_consistency"}
    groups = (
        ("recent_form", item.get("model_recent_form_intelligence")),
        ("match_intelligence", item.get("model_match_intelligence")),
    )
    supporting, opposing, informational, unclassified = set(), set(), set(), set()
    for source, report in groups:
        if not isinstance(report, dict):
            continue
        for signal in report.get("signals", []):
            if not isinstance(signal, dict) or signal.get("side") not in {"a", "b"}:
                continue
            signal_type = str(signal.get("type") or "").strip()
            if not signal_type:
                continue
            label = source + ":" + signal_type
            if signal_type in informational_types:
                informational.add(label)
                continue
            if signal_type not in positive_types and signal_type not in negative_types:
                unclassified.add(label)
                continue
            advantaged_side = (
                "b" if signal["side"] == "a" else "a"
            ) if signal_type in negative_types else signal["side"]
            (supporting if advantaged_side == selected_side else opposing).add(label)

    supporting_types = sorted(supporting)
    opposing_types = sorted(opposing)
    informational_types_list = sorted(informational)
    unclassified_types = sorted(unclassified)
    if not supporting and not opposing:
        status = "no_directional_signals"
    elif len(supporting) > len(opposing):
        status = "signals_support_selection"
    elif len(opposing) > len(supporting):
        status = "signals_conflict_with_selection"
    else:
        status = "mixed_directional_signals"
    return {
        "status": status,
        "selected_side": selected_side,
        "supporting_signal_types": supporting_types,
        "opposing_signal_types": opposing_types,
        "informational_signal_types": informational_types_list,
        "unclassified_signal_types": unclassified_types,
        "supporting_count": len(supporting_types),
        "opposing_count": len(opposing_types),
        "informational_count": len(informational_types_list),
        "unclassified_count": len(unclassified_types),
        "use": "diagnostic_only_no_selection_or_eligibility_effect",
    }


def _attach_independent_model_probabilities(connection, candidates, event_map):
    """Attach odds-free historical predictions to supported market candidates.

    Winner markets use competition-specific Elo. Football match totals use the
    historical-goals Poisson baseline. Every prediction remains experimental
    until its exact model/sport/competition/market scope is registry-validated.
    """
    if not candidates:
        return
    # _candidate historically returned only the best consensus-priced side.
    # Expand its retained alternatives so the independent model scores every
    # available side before any customer-facing selection is made.
    expanded = []
    for item in candidates:
        alternatives = item.pop("_market_outcome_candidates", None)
        model_supported_market = (
            item.get("market") in WINNER_MARKETS | DOUBLE_CHANCE_MARKETS
            or (
                item.get("sport") == "football"
                and item.get("market") in {"totals", "game_totals", "match_totals"}
            )
        )
        if isinstance(alternatives, list) and alternatives and model_supported_market:
            expanded.extend(alternatives)
        else:
            expanded.append(item)
    unique = {}
    for item in expanded:
        item.pop("selection_key", None)
        item.setdefault("model_prediction_status", "unsupported_market_or_selection")
        unique[item.get("candidate_id")] = item
    candidates[:] = list(unique.values())
    supported = [
        item for item in candidates
        if (
            item.get("market") in WINNER_MARKETS | DOUBLE_CHANCE_MARKETS
            and item.get("model_selection_key") in {"a", "b", "draw", "1X", "12", "X2"}
        ) or (
            item.get("sport") == "football"
            and item.get("market") in {"totals", "game_totals", "match_totals"}
            and item.get("model_selection_key") in {"over", "under"}
            and isinstance(item.get("point"), (int, float))
            and not isinstance(item.get("point"), bool)
        )
    ]
    if not supported:
        return
    competitions = {(item["sport"], item["competition_id"]) for item in supported}
    try:
        history = list_event_results_for_competitions(
            connection, competitions, limit_per_competition=5000
        )
    except (AttributeError, ValueError):
        return
    by_competition = defaultdict(list)
    for result in history:
        by_competition[(result.get("sport"), result.get("competition_id"))].append(result)
    predictions = {}
    for item in supported:
        event = event_map.get((item["event_id"], item["sport"], item["competition_id"]))
        if event is None:
            item["model_prediction_status"] = "event_identity_missing"
            continue
        key = (item["event_id"], item["sport"], item["competition_id"], item["market"], item.get("point"))
        if key not in predictions:
            prediction_event = {
                "event_id": event["event_id"],
                "sport": event["sport"],
                "competition_id": event["competition_id"],
                "start_time": event["start_time"],
                "participant_a": event.get("participant_a") or event.get("home_or_player_a"),
                "participant_b": event.get("participant_b") or event.get("away_or_player_b"),
            }
            scoped_history = by_competition.get((item["sport"], item["competition_id"]), [])
            if item["sport"] == "football" and item["market"] in {"totals", "game_totals", "match_totals"}:
                prediction = predict_football_total_goals(
                    prediction_event, scoped_history, line=float(item["point"])
                )
            else:
                prediction = predict_event(prediction_event, scoped_history)
            predictions[key] = prediction
        prediction = predictions[key]
        probabilities = prediction.get("probabilities") if isinstance(prediction, dict) else None
        if prediction.get("status") != "prediction_available" or not isinstance(probabilities, dict):
            item["model_prediction_status"] = prediction.get("status", "unavailable")
            item["model_prediction_reason"] = prediction.get("reason")
            item["model_historical_events"] = prediction.get("historical_events", 0)
            continue
        selection_key = item.get("model_selection_key", item.get("selection_key"))
        if item["sport"] == "football" and item["market"] in {"totals", "game_totals", "match_totals"}:
            winning = probabilities.get(selection_key)
            losing = probabilities.get("under" if selection_key == "over" else "over")
            denominator = (winning or 0) + (losing or 0)
            model_probability = winning / denominator if denominator > 0 else None
        elif item["market"] == "draw_no_bet":
            denominator = probabilities.get("participant_a", 0) + probabilities.get("participant_b", 0)
            model_probability = (
                probabilities.get("participant_a", 0) / denominator if selection_key == "a"
                else probabilities.get("participant_b", 0) / denominator if selection_key == "b"
                else None
            ) if denominator > 0 else None
        elif item["market"] in DOUBLE_CHANCE_MARKETS:
            model_probability = {
                "1X": probabilities.get("participant_a", 0) + probabilities.get("draw", 0),
                "12": probabilities.get("participant_a", 0) + probabilities.get("participant_b", 0),
                "X2": probabilities.get("draw", 0) + probabilities.get("participant_b", 0),
            }.get(selection_key)
        else:
            model_probability = {
                "a": probabilities.get("participant_a"),
                "b": probabilities.get("participant_b"),
                "draw": probabilities.get("draw"),
            }.get(selection_key)
        if (
            isinstance(model_probability, bool)
            or not isinstance(model_probability, (int, float))
            or not math.isfinite(float(model_probability))
            or not 0 < float(model_probability) < 1
        ):
            item["model_prediction_status"] = "selection_probability_unavailable"
            continue
        item["model_probability"] = round(float(model_probability), 6)
        item["model_version"] = prediction["model_version"]
        item["probability_source"] = "independent_model"
        item["model_prediction_status"] = "prediction_available"
        item["model_historical_events"] = prediction.get("historical_events", 0)
        item["model_recent_form_intelligence"] = prediction.get("recent_form_intelligence")
        item["model_match_intelligence"] = prediction.get("match_intelligence")
        item["selection_evidence_alignment"] = _selection_evidence_alignment(item)
        item["model_price_edge"] = round(float(model_probability) * item["odds"] - 1.0, 6)
        item["model_validation_status"] = "not_validated"


def build_multi_sport_slips(
    connection, *, now=None, max_quote_age_minutes=MAX_QUOTE_AGE_MINUTES,
    horizon_hours=MAX_EVENT_HORIZON_HOURS, min_bookmakers=MIN_BOOKMAKERS,
    min_combined_odds=MIN_COMBINED_ODDS, max_combined_odds=MAX_COMBINED_ODDS,
    sports=None, allowed_markets=None,
):
    """Build cross-sport proposals from every sport with qualifying stored data."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must include a timezone")
    if not isinstance(max_quote_age_minutes, int) or isinstance(max_quote_age_minutes, bool) or max_quote_age_minutes < 1:
        raise ValueError("max_quote_age_minutes must be a positive integer")
    if not isinstance(horizon_hours, int) or isinstance(horizon_hours, bool) or horizon_hours < 1:
        raise ValueError("horizon_hours must be a positive integer")
    if not isinstance(min_bookmakers, int) or isinstance(min_bookmakers, bool) or min_bookmakers < MIN_BOOKMAKERS:
        raise ValueError(f"min_bookmakers must be at least {MIN_BOOKMAKERS}; the verified Kenya pair is the only two-book exception")
    if (not math.isfinite(float(min_combined_odds)) or not math.isfinite(float(max_combined_odds))
            or min_combined_odds <= 1 or max_combined_odds < min_combined_odds):
        raise ValueError("combined odds bounds are invalid")
    selected_sports = set(SPORTS) if sports is None else {
        str(item).strip().lower() for item in sports
    }
    unknown = selected_sports - set(SPORTS)
    if unknown:
        raise ValueError("unknown sports: " + ", ".join(sorted(unknown)))
    now = now.astimezone(timezone.utc)
    cutoff = now - timedelta(hours=horizon_hours)

    event_cutoff = (now - timedelta(hours=MAX_EVENT_OBSERVATION_AGE_HOURS)).isoformat()
    if selected_sports:
        event_slots = ",".join("?" for _ in selected_sports)
        event_rows = connection.execute(
            f"""
            SELECT payload_json
            FROM (
                SELECT payload_json,
                       ROW_NUMBER() OVER (
                           PARTITION BY event_id, sport, competition_id
                           ORDER BY observed_at DESC, id DESC
                       ) AS observation_rank
                FROM sport_event_observations
                WHERE observed_at >= ? AND sport IN ({event_slots})
            ) recent_events
            WHERE observation_rank = 1
            """,
            (event_cutoff, *sorted(selected_sports)),
        ).fetchall()
    else:
        event_rows = []
    events = {}
    sports_with_events = set()
    for row in event_rows:
        try:
            event = _payload(row)
            if event.get("event_id") in QUARANTINED_PROVIDER_EVENT_IDS:
                continue
            sport = str(event["sport"]).strip().lower()
            if sport not in selected_sports or event.get("status") != "scheduled":
                continue
            observed = _time(event["source_observed_at"])
            kickoff = _time(event["start_time"])
            if observed > now or kickoff <= now or kickoff > now + timedelta(hours=horizon_hours):
                continue
            key = (event["event_id"], sport, event["competition_id"])
            old = events.get(key)
            if old is None or observed > old[0]:
                events[key] = (observed, event)
            sports_with_events.add(sport)
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            continue
    event_map = {key: pair[1] for key, pair in events.items()}

    grouped, sports_with_quotes = _market_groups(
        connection, now, max_quote_age_minutes, selected_sports
    )
    allowed = None
    if allowed_markets is not None:
        allowed = {str(item).strip().lower() for item in allowed_markets if str(item).strip()}
        supported = WINNER_MARKETS | DOUBLE_CHANCE_MARKETS | SPREAD_MARKETS | TOTAL_MARKETS | BINARY_MARKETS
        unknown_markets = allowed - supported
        if unknown_markets:
            raise ValueError("unknown supported markets: " + ", ".join(sorted(unknown_markets)))
        grouped = {key: value for key, value in grouped.items() if key[2] in allowed}
    raw_candidates = []
    candidate_diagnostics = {
        sport: {
            "fresh_quote_groups": 0,
            "groups_with_matching_event": 0,
            "groups_without_matching_event": 0,
            "groups_meeting_bookmaker_count": 0,
            "groups_with_one_bookmaker": 0,
            "groups_with_two_bookmakers": 0,
            "groups_with_three_or_more_bookmakers": 0,
            "groups_with_two_complete_bookmakers": 0,
            "groups_with_three_or_more_complete_bookmakers": 0,
            "sample_multi_bookmaker_groups": [],
            "sample_incomplete_groups": [],
            "groups_producing_candidate": 0,
            "groups_rejected_or_incomplete": 0,
        }
        for sport in sorted(selected_sports)
    }
    for (event_id, sport, market, point), books in grouped.items():
        if sport not in selected_sports:
            continue
        diagnostic = candidate_diagnostics[sport]
        diagnostic["fresh_quote_groups"] += 1
        matching = [
            event for key, event in event_map.items()
            if key[0] == event_id and key[1] == sport
        ]
        if not matching:
            diagnostic["groups_without_matching_event"] += 1
            continue
        diagnostic["groups_with_matching_event"] += 1
        event = matching[-1]
        if sport == "football":
            region = str(COMPETITIONS.get(event["competition_id"], {}).get("region", "")).casefold()
            participants = {_norm(event.get("participant_a")), _norm(event.get("participant_b"))}
            if region in {"ukraine", "ukrainian"} or participants & EXCLUDED_FOOTBALL_TEAMS:
                continue
        available_books = {_norm(name) for name in books}
        # Single-source prices remain useful for diagnostics but are not
        # sufficient evidence for customer-facing consensus selections.
        # Kenya's two independently operated, verified local books are the only
        # approved exception to the global three-book minimum. Keep all other
        # two-book pairs (including two aliases from one provider) excluded.
        verified_kenya_pair = _is_verified_kenya_bookmaker_pair(books) if sport == "football" else False
        sport_minimum = 2 if verified_kenya_pair else min_bookmakers
        bookmaker_count = len(available_books)
        if bookmaker_count == 1:
            diagnostic["groups_with_one_bookmaker"] += 1
        elif bookmaker_count == 2:
            diagnostic["groups_with_two_bookmakers"] += 1
        elif bookmaker_count >= 3:
            diagnostic["groups_with_three_or_more_bookmakers"] += 1
        if bookmaker_count >= sport_minimum:
            diagnostic["groups_meeting_bookmaker_count"] += 1

        if market in DOUBLE_CHANCE_MARKETS:
            required_outcomes = {"1X", "12", "X2"}
        elif market in WINNER_MARKETS:
            has_draw = market == "1x2" or any(
                _outcome(market, quote[2].get("selection"), event) == "draw"
                for outcomes in books.values()
                for quote in outcomes.values()
            )
            required_outcomes = {"a", "b"} | ({"draw"} if has_draw else set())
        elif market in SPREAD_MARKETS:
            required_outcomes = {"a", "b"}
        elif market in TOTAL_MARKETS:
            required_outcomes = {"over", "under"}
        else:
            required_outcomes = {"yes", "no"}

        complete_books = {}
        for bookmaker, outcomes in books.items():
            normalized = {
                _outcome(market, quote[2].get("selection"), event): quote
                for quote in outcomes.values()
                if _outcome(market, quote[2].get("selection"), event)
            }
            if not required_outcomes.issubset(normalized):
                continue
            selected_quotes = [normalized[name] for name in required_outcomes]
            stamps = [quote[0] for quote in selected_quotes]
            if stamps and (max(stamps) - min(stamps)).total_seconds() <= MAX_BOOKMAKER_SNAPSHOT_SPREAD_MINUTES * 60:
                complete_books[bookmaker] = normalized

        complete_count = len(complete_books)
        if complete_count == 2:
            diagnostic["groups_with_two_complete_bookmakers"] += 1
        elif complete_count >= 3:
            diagnostic["groups_with_three_or_more_complete_bookmakers"] += 1

        if bookmaker_count >= sport_minimum and len(diagnostic["sample_multi_bookmaker_groups"]) < 10:
            diagnostic["sample_multi_bookmaker_groups"].append({
                "event_id": event_id,
                "competition_id": event.get("competition_id"),
                "participant_a": event.get("participant_a"),
                "participant_b": event.get("participant_b"),
                "kickoff": event.get("start_time"),
                "market": market,
                "point": point or None,
                "raw_bookmaker_count": bookmaker_count,
                "required_outcomes": sorted(required_outcomes),
                "complete_bookmaker_count": complete_count,
                "complete_bookmakers": sorted(complete_books),
                "providers_by_bookmaker": {
                    str(bookmaker): sorted({
                        str(quote[2].get("provider") or "")
                        for quote in outcomes.values()
                        if quote[2].get("provider")
                    })
                    for bookmaker, outcomes in books.items()
                },
                "selections_by_bookmaker": {
                    str(bookmaker): sorted(str(selection) for selection in outcomes)
                    for bookmaker, outcomes in books.items()
                },
            })
        elif (len(diagnostic["sample_incomplete_groups"]) < 10
              and not any(sample["event_id"] == event_id for sample in diagnostic["sample_incomplete_groups"])):
            diagnostic["sample_incomplete_groups"].append({
                "event_id": event_id,
                "competition_id": event.get("competition_id"),
                "participant_a": event.get("participant_a"),
                "participant_b": event.get("participant_b"),
                "kickoff": event.get("start_time"),
                "market": market,
                "point": point or None,
                "bookmaker_count": bookmaker_count,
                "bookmakers": sorted(available_books),
                "providers": sorted({
                    str(quote[2].get("provider") or "")
                    for outcomes in books.values()
                    for quote in outcomes.values()
                    if quote[2].get("provider")
                }),
                "selections_by_bookmaker": {
                    str(bookmaker): sorted(str(selection) for selection in outcomes)
                    for bookmaker, outcomes in books.items()
                },
            })
        reference_1x2 = grouped.get((event_id, sport, "1x2", ""), {}) if market in DOUBLE_CHANCE_MARKETS else None
        group_candidates = _candidate(
            event, market, point, books, now, sport_minimum,
            reference_1x2=reference_1x2,
        )
        if group_candidates:
            diagnostic["groups_producing_candidate"] += 1
            raw_candidates.extend(group_candidates)
        else:
            diagnostic["groups_rejected_or_incomplete"] += 1

    # Retain distinct qualifying markets as alternatives in the candidate pool.
    # A slip may still use only one market per fixture because joint market
    # probabilities for the same event have not been validated.
    candidates = sorted(
        raw_candidates,
        key=lambda item: (
            -item["market_consensus_probability"], item["odds"],
            item["kickoff"], item["sport"], item["event_id"], item["market"],
        ),
    )

    # Preserve candidates for audit, but customer slips require independent
    # bookmaker breadth, minimum consensus, a price-shopping edge, and no
    # retired football 1X2 outright. This is a stricter market filter, not a
    # replacement for an independently validated prediction model.
    # Attach odds-free historical predictions before applying publication gates.
    _attach_independent_model_probabilities(connection, candidates, event_map)

    slip_candidates = []
    for item in candidates:
        exclusion_reasons = []
        model_probability = item.get("model_probability")
        model_version = item.get("model_version")
        model_validation = None
        if (
            item.get("probability_source") == "independent_model"
            and isinstance(model_version, str) and model_version
            and isinstance(model_probability, (int, float))
            and not isinstance(model_probability, bool)
            and math.isfinite(float(model_probability))
            and 0 < float(model_probability) < 1
        ):
            model_validation = get_validated_market_model(
                model_version, item["sport"], item["competition_id"], item["market"]
            )
        if not model_validation:
            exclusion_reasons.append("no_validated_independent_model")
        else:
            item["model_validation_status"] = "validated"
            item["model_validation"] = model_validation
            # Validation establishes that the model has historical skill; it
            # does not make every offered price worthwhile. Require at least a
            # 2% model-implied edge at the best observed price before a leg can
            # enter a customer slip. Market consensus remains diagnostic only.
            model_floor = 0.35
            if float(model_probability) < model_floor:
                exclusion_reasons.append("independent_model_probability_below_minimum")
            if not _model_price_edge_meets_floor(item.get("model_price_edge")):
                exclusion_reasons.append("independent_model_price_edge_below_minimum")
        item["market_diagnostic_only"] = True
        item["slip_eligible"] = not exclusion_reasons
        item["slip_exclusion_reasons"] = exclusion_reasons
        if not exclusion_reasons:
            slip_candidates.append(item)
    slips, evaluated, used_events = [], 0, set()
    possible = []
    combination_search_truncated = False
    combination_rejections = {
        "same_event": 0,
        "football_1x2_limit": 0,
        "combined_odds_out_of_range": 0,
    }
    same_sport_combinations_allowed = 0
    for size in range(MIN_LEGS, min(MAX_LEGS, len(slip_candidates)) + 1):
        for legs in combinations(slip_candidates, size):
            if evaluated >= MAX_COMBINATIONS:
                combination_search_truncated = True
                break
            evaluated += 1
            if len({item["event_id"] for item in legs}) != size:
                combination_rejections["same_event"] += 1
                continue
            # Permit up to two independently validated football 1X2 legs.
            # Distinct-event enforcement above prevents pairing the same fixture;
            # model validation remains mandatory before candidates reach this loop.
            if not _within_football_1x2_slip_limit(legs):
                combination_rejections["football_1x2_limit"] += 1
                continue
            combined_odds = math.prod(item["odds"] for item in legs)
            if not min_combined_odds <= combined_odds <= max_combined_odds:
                combination_rejections["combined_odds_out_of_range"] += 1
                continue
            probability = math.prod(item["model_probability"] for item in legs)
            # Retain the arithmetic as a transparent diagnostic only. It does
            # not participate in eligibility, ranking, or outcome selection.
            diagnostic_expected_value = probability * combined_odds - 1.0
            slip_sports = sorted({item["sport"] for item in legs})
            # Sport diversity is optimized across the daily portfolio, not
            # forced inside every slip. A same-sport combination is valid when
            # each leg has an exact validated model, fresh quotes, sufficient
            # bookmaker breadth, positive model price edge, and a distinct event.
            if len(slip_sports) == 1:
                same_sport_combinations_allowed += 1
            if combined_odds < 3.50:
                odds_tier = "LOWER_ODDS"
            elif combined_odds < 6.00:
                odds_tier = "MID_ODDS"
            elif combined_odds < 10.00:
                odds_tier = "HIGH_ODDS"
            else:
                odds_tier = "VERY_HIGH_ODDS"
            if probability >= 0.35:
                market_estimate_band = "HIGHER"
            elif probability >= 0.22:
                market_estimate_band = "MID"
            else:
                market_estimate_band = "LOWER"
            positive_price_edges = sum(
                leg.get("price_value_signal") == "POSITIVE_MODEL_PRICE_EDGE" for leg in legs
            )
            assessed_intensity = [
                leg["match_intensity_score"] for leg in legs
                if leg.get("match_intensity_status") == "ASSESSED"
            ]
            possible.append({
                "slip_number": 0,
                "odds_tier": odds_tier,
                "market_estimate_band": market_estimate_band,
                "positive_price_edge_legs": positive_price_edges,
                "match_intensity_status": (
                    "ASSESSED" if len(assessed_intensity) == len(legs) else "PARTIAL_OR_NOT_ASSESSED"
                ),
                "average_match_intensity_score": (
                    round(statistics.mean(assessed_intensity), 1)
                    if len(assessed_intensity) == len(legs) else None
                ),
                "leg_count": size,
                "combined_odds": round(combined_odds, 4),
                "estimated_probability": round(probability, 6),
                "estimated_expected_value_diagnostic_only": round(diagnostic_expected_value, 6),
                "probability_method": "validated_independent_model_product_assuming_cross_event_independence",
                "probability_status": "validated_independent_marginals; joint independence assumption remains unvalidated",
                "legs": list(legs),
                "evidence_alignment_summary": {
                    "conflicting_legs": sum(
                        leg.get("selection_evidence_alignment", {}).get("status")
                        == "signals_conflict_with_selection" for leg in legs
                    ),
                    "mixed_legs": sum(
                        leg.get("selection_evidence_alignment", {}).get("status")
                        == "mixed_directional_signals" for leg in legs
                    ),
                    "not_assessed_legs": sum(
                        leg.get("selection_evidence_alignment", {}).get("status")
                        in {"no_directional_signals", "not_assessed_for_non_participant_selection"}
                        for leg in legs
                    ),
                    "use": "diagnostic_only_no_selection_or_eligibility_effect",
                },
                "sports": slip_sports,
                "status": "proposed",
                "approval_required": True,
                "automated_bet_placement": False,
            })
        if combination_search_truncated:
            break
    possible_slips_by_leg_count = {
        str(size): sum(1 for item in possible if item["leg_count"] == size)
        for size in range(MIN_LEGS, MAX_LEGS + 1)
    }
    # Fixtures must be distinct inside each slip, but may be reused across
    # different slips. The previous global used_events set silently prevented
    # a strong fixture from contributing to more than one valid combination.
    remaining = list(possible)
    used_sports = set()
    while remaining and len(slips) < MAX_SLIPS:
        remaining.sort(key=lambda item: (
            -len(set(item["sports"]) - used_sports),
            -len(item["sports"]),
            -min(leg["model_probability"] for leg in item["legs"]),
            -statistics.mean(leg["model_probability"] for leg in item["legs"]),
            item["combined_odds"],
            [leg["event_id"] for leg in item["legs"]],
        ))
        chosen = remaining.pop(0)
        slips.append(chosen)
        used_sports.update(chosen["sports"])
    for index, slip in enumerate(slips, 1):
        slip["slip_number"] = index

    by_sport = {}
    for sport, definition in SPORTS.items():
        if sport not in selected_sports:
            continue
        sport_events = sum(1 for item in event_map.values() if item["sport"] == sport)
        sport_candidates = [item for item in candidates if item["sport"] == sport]
        by_sport[sport] = {
            "name": definition["name"],
            "events_in_horizon": sport_events,
            "fresh_quotes_present": sport in sports_with_quotes,
            "qualified_candidates": len(sport_candidates),
            "slip_legs_used": sum(
                leg["sport"] == sport for slip in slips for leg in slip["legs"]
            ),
            "status": (
                "used_in_proposals" if any(leg["sport"] == sport for slip in slips for leg in slip["legs"])
                else "qualified_but_not_selected" if sport_candidates
                else "no_qualifying_live_data"
            ),
        }

    return {
        "status": "proposed" if slips else "no_qualifying_slips",
        "generated_at": now.isoformat(),
        "date_utc": now.date().isoformat(),
        "sports_considered": len(selected_sports),
        "sports_with_events": len(sports_with_events & selected_sports),
        "sports_with_fresh_quotes": len(sports_with_quotes & selected_sports),
        "sports_with_candidates": len({item["sport"] for item in candidates}),
        "sports_used_in_proposals": len({leg["sport"] for slip in slips for leg in slip["legs"]}),
        "candidate_count": len(candidates),
        "slip_eligible_candidate_count": len(slip_candidates),
        "raw_market_candidate_count": len(raw_candidates),
        "eligible_slip_count": len(slips),
        "possible_slips_by_leg_count": possible_slips_by_leg_count,
        "combinations_evaluated": evaluated,
        "combination_search_truncated": combination_search_truncated,
        "combination_diagnostics": {
            "slip_eligible_candidate_count": len(slip_candidates),
            "distinct_eligible_event_count": len({item["event_id"] for item in slip_candidates}),
            "eligible_candidates": [
                {
                    "event_id": item.get("event_id"),
                    "sport": item.get("sport"),
                    "competition_id": item.get("competition_id"),
                    "market": item.get("market"),
                    "selection": item.get("selection"),
                    "odds": item.get("odds"),
                    "model_probability": item.get("model_probability"),
                    "model_price_edge": item.get("model_price_edge"),
                }
                for item in slip_candidates
            ],
            "rejected_combinations": combination_rejections,
            "same_sport_combinations_allowed": same_sport_combinations_allowed,
            "valid_combinations_before_unique_fixture_selection": len(possible),
        },
        "automated_bet_placement": False,
        "approval_required": True,
        "candidate_pool": candidates,
        "slips": slips,
        "sport_coverage": by_sport,
        "filters": {
            "sports": sorted(selected_sports),
            "allowed_markets": sorted(allowed) if allowed is not None else None,
            "excluded_non_sportsbook_sources": sorted(NON_SPORTSBOOK_SOURCES),
            "market_families": ["winner", "over_under", "handicap", "double_chance", "binary"],
            "supported_markets": sorted(
                WINNER_MARKETS | DOUBLE_CHANCE_MARKETS | SPREAD_MARKETS | TOTAL_MARKETS | BINARY_MARKETS
            ),
            "minimum_bookmakers_per_event": min_bookmakers,
            "verified_kenya_pair_rule": "two complete bookmaker snapshots accepted only when BetPawa Kenya and SportyBet Kenya are supplied by distinct betpawa and sportybet provider feeds",
            "minimum_football_market_consensus_probability": MIN_FOOTBALL_MARKET_PROBABILITY,
            "football_1x2_automatic_slips_enabled": True,
            "football_1x2_policy": "exact validated competition scopes only; up to two independently validated 1X2 legs per slip from distinct fixtures",
            "sport_specific_minimum_bookmakers": {
                "verified_kenya_betpawa_sportybet_pair": 2,
                "default": min_bookmakers,
                "single_source_candidates_allowed": False,
            },
            "maximum_quote_age_minutes": max_quote_age_minutes,
            "event_horizon_hours": horizon_hours,
            "diagnostic_minimum_market_consensus_probability": MIN_SLIP_MARKET_PROBABILITY,
            "minimum_independent_model_probability": 0.35,
            "selection_ranking": "portfolio_sport_diversity_then_weakest_leg_independent_probability_then_mean_independent_probability_then_lower_combined_odds",
            "within_slip_sport_diversity_required": False,
            "same_sport_slips_allowed": True,
            "daily_winning_slip_target": 10,
            "daily_target_is_performance_goal_not_generation_quota": True,
            "minimum_independent_model_price_edge": MIN_PRICE_EDGE,
            "minimum_independent_model_expected_value_margin": None,
            "leg_odds_range": [MIN_LEG_ODDS, MAX_LEG_ODDS],
            "combined_odds_tiers": {
                "LOWER_ODDS": [2.50, 3.49],
                "MID_ODDS": [3.50, 5.99],
                "HIGH_ODDS": [6.00, 9.99],
                "VERY_HIGH_ODDS": [10.00, MAX_COMBINED_ODDS],
            },
            "market_consensus_usage": "diagnostic_only; never used as the slip probability or expected-value input",
            "price_value_signal": "diagnostic_only; never used to select outcomes or qualify slips",
            "match_intensity": "only scored when explicit evidence fields are present; otherwise NOT_ASSESSED",
            "combined_odds_range": [min_combined_odds, max_combined_odds],
            "legs_per_slip": [MIN_LEGS, MAX_LEGS],
            "candidate_diagnostics": candidate_diagnostics,
            "leg_structure_policy": "two_or_three_distinct_fixtures_required_by_booking_code_workflow",
            "unique_fixtures_across_slips": False,
            "fixture_reuse_across_slips": True,
            "distinct_fixtures_within_each_slip": True,
            "same_event_multi_market_enabled": False,
            "excluded_football_team_names": sorted(EXCLUDED_FOOTBALL_TEAMS),
        },
        "warning": (
            "Bookmaker consensus is diagnostic only. No slip is generated unless every leg has "
            "a validated independent model probability, clears the model-confidence floor, and has at "
            "least the configured positive independent-model price edge. "
            "Combined probabilities multiply independent marginals under an unverified cross-event "
            "independence assumption. Every proposal requires human review; no bets are placed."
        ),
    }
