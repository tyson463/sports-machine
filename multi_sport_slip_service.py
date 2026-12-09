"""Multi-sport slip proposals from fresh, multi-bookmaker market snapshots.

This is a conservative market-consensus selector, not an independently validated
prediction model. It supports winner and over/under markets across registered
sports, never invents probabilities, and never places bets.
"""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from itertools import combinations
import hashlib
import json
import math
import statistics

from sport_market_registry import SPORTS, COMPETITIONS

MAX_QUOTE_AGE_MINUTES = 360
MAX_EVENT_HORIZON_HOURS = 72
MAX_BOOKMAKER_SNAPSHOT_SPREAD_MINUTES = 15
MIN_BOOKMAKERS = 3
MIN_MARKET_PROBABILITY = 0.55
MIN_LEG_ODDS = 1.20
MAX_LEG_ODDS = 2.20
MIN_COMBINED_ODDS = 2.50
MAX_COMBINED_ODDS = 3.00
MIN_LEGS = 2
MAX_LEGS = 4
MAX_SLIPS = 10
MAX_COMBINATIONS = 20000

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


def _market_groups(connection, now, max_age_minutes):
    cutoff = now - timedelta(minutes=max_age_minutes)
    rows = connection.execute(
        "SELECT payload_json FROM sport_market_quotes"
    ).fetchall()
    grouped = defaultdict(lambda: defaultdict(dict))
    sports_with_quotes = set()
    for row in rows:
        try:
            quote = _payload(row)
            captured = _time(quote["captured_at"])
            if captured > now or captured < cutoff:
                continue
            sport = str(quote["sport"]).strip().lower()
            market = str(quote["market"]).strip().lower()
            if sport not in SPORTS:
                continue
            if market not in set(SPORTS[sport]["markets"]):
                continue
            if market not in WINNER_MARKETS | DOUBLE_CHANCE_MARKETS | SPREAD_MARKETS | TOTAL_MARKETS | BINARY_MARKETS:
                continue
            bookmaker = _norm(quote.get("bookmaker"))
            if not bookmaker:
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


def _candidate(event, market, point, bookmaker_quotes, now, min_bookmakers):
    if market in DOUBLE_CHANCE_MARKETS:
        required = {"1X", "12", "X2"}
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
        # Quarter/whole-number handicap lines can settle partially or push.
        # Keep only half-point lines so the two-way consensus is interpretable.
        if not math.isfinite(line) or abs(line * 2 - round(line * 2)) > 1e-8 or abs(line - round(line)) < 1e-8:
            return None
    elif market in TOTAL_MARKETS:
        required = {"over", "under"}
    else:
        required = {"yes", "no"}

    by_book = []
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
        if (max(stamps) - min(stamps)).total_seconds() > MAX_BOOKMAKER_SNAPSHOT_SPREAD_MINUTES * 60:
            continue
        inverse = [1 / item[1] for item in selected]
        total = sum(inverse)
        if total <= 0:
            continue
        by_book.append({name: value / total for name, value in zip(sorted(required), inverse)})
        for name, item in outcomes.items():
            if name in required:
                prices[name].append(item[1])
                price_timestamps[name].append(item[0])
        accepted.append(bookmaker)

    if len(accepted) < min_bookmakers:
        return None
    consensus = {
        name: statistics.mean(book[name] for book in by_book)
        for name in sorted(required)
    }
    chosen = max(consensus, key=consensus.get)
    probability = consensus[chosen]
    odds = statistics.median(prices[chosen])
    if probability < MIN_MARKET_PROBABILITY or not MIN_LEG_ODDS <= odds <= MAX_LEG_ODDS:
        return None

    if market in SPREAD_MARKETS:
        line = float(point)
        if chosen == "a":
            selection = f"{event['participant_a']} ({line:+g})"
        else:
            selection = f"{event['participant_b']} ({-line:+g})"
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
        "price_checked_at": max(price_timestamps[chosen]).isoformat(),
        "market_consensus_probability": round(probability, 6),
        "bookmaker_count": len(accepted),
        "bookmakers": sorted(accepted),
        "probability_source": "mean_no_vig_bookmaker_consensus",
        "model_validation": "not_claimed",
    }


def build_multi_sport_slips(
    connection, *, now=None, max_quote_age_minutes=MAX_QUOTE_AGE_MINUTES,
    horizon_hours=MAX_EVENT_HORIZON_HOURS, min_bookmakers=MIN_BOOKMAKERS,
    min_combined_odds=MIN_COMBINED_ODDS, max_combined_odds=MAX_COMBINED_ODDS,
    sports=None,
):
    """Build cross-sport proposals from every sport with qualifying stored data."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must include a timezone")
    if not isinstance(max_quote_age_minutes, int) or isinstance(max_quote_age_minutes, bool) or max_quote_age_minutes < 1:
        raise ValueError("max_quote_age_minutes must be a positive integer")
    if not isinstance(horizon_hours, int) or isinstance(horizon_hours, bool) or horizon_hours < 1:
        raise ValueError("horizon_hours must be a positive integer")
    if not isinstance(min_bookmakers, int) or isinstance(min_bookmakers, bool) or min_bookmakers < 2:
        raise ValueError("min_bookmakers must be at least 2")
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

    event_rows = connection.execute(
        "SELECT payload_json FROM sport_event_observations"
    ).fetchall()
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

    grouped, sports_with_quotes = _market_groups(connection, now, max_quote_age_minutes)
    raw_candidates = []
    for (event_id, sport, market, point), books in grouped.items():
        if sport not in selected_sports:
            continue
        matching = [
            event for key, event in event_map.items()
            if key[0] == event_id and key[1] == sport
        ]
        if not matching:
            continue
        event = matching[-1]
        if sport == "football":
            region = str(COMPETITIONS.get(event["competition_id"], {}).get("region", "")).casefold()
            participants = {_norm(event.get("participant_a")), _norm(event.get("participant_b"))}
            if region in {"ukraine", "ukrainian"} or participants & EXCLUDED_FOOTBALL_TEAMS:
                continue
        candidate = _candidate(event, market, point, books, now, min_bookmakers)
        if candidate:
            raw_candidates.append(candidate)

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

    slips, evaluated, used_events = [], 0, set()
    possible = []
    for size in range(MIN_LEGS, min(MAX_LEGS, len(candidates)) + 1):
        for legs in combinations(candidates, size):
            evaluated += 1
            if evaluated > MAX_COMBINATIONS:
                break
            if len({item["event_id"] for item in legs}) != size:
                continue
            combined_odds = math.prod(item["odds"] for item in legs)
            if not min_combined_odds <= combined_odds <= max_combined_odds:
                continue
            probability = math.prod(item["market_consensus_probability"] for item in legs)
            slip_sports = sorted({item["sport"] for item in legs})
            if len(selected_sports) > 1 and len({item["sport"] for item in candidates}) > 1 and len(slip_sports) < 2:
                continue
            possible.append({
                "slip_number": 0,
                "leg_count": size,
                "combined_odds": round(combined_odds, 4),
                "estimated_probability": round(probability, 6),
                "probability_method": "market_consensus_product_assuming_independence",
                "legs": list(legs),
                "sports": slip_sports,
                "status": "proposed",
                "approval_required": True,
                "automated_bet_placement": False,
            })
        if evaluated > MAX_COMBINATIONS:
            break
    remaining = list(possible)
    used_sports = set()
    while remaining and len(slips) < MAX_SLIPS:
        eligible = [
            item for item in remaining
            if not ({leg["event_id"] for leg in item["legs"]} & used_events)
        ]
        if not eligible:
            break
        eligible.sort(key=lambda item: (
            -len(set(item["sports"]) - used_sports),
            -len(item["sports"]),
            -item["estimated_probability"],
            -item["combined_odds"],
            [leg["event_id"] for leg in item["legs"]],
        ))
        chosen = eligible[0]
        slips.append(chosen)
        used_events.update(leg["event_id"] for leg in chosen["legs"])
        used_sports.update(chosen["sports"])
        remaining.remove(chosen)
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
        "raw_market_candidate_count": len(raw_candidates),
        "eligible_slip_count": len(slips),
        "automated_bet_placement": False,
        "approval_required": True,
        "candidate_pool": candidates,
        "slips": slips,
        "sport_coverage": by_sport,
        "filters": {
            "sports": sorted(selected_sports),
            "market_families": ["winner", "over_under", "handicap", "double_chance", "binary"],
            "supported_markets": sorted(
                WINNER_MARKETS | DOUBLE_CHANCE_MARKETS | SPREAD_MARKETS | TOTAL_MARKETS | BINARY_MARKETS
            ),
            "minimum_bookmakers_per_event": min_bookmakers,
            "maximum_quote_age_minutes": max_quote_age_minutes,
            "event_horizon_hours": horizon_hours,
            "minimum_market_consensus_probability": MIN_MARKET_PROBABILITY,
            "leg_odds_range": [MIN_LEG_ODDS, MAX_LEG_ODDS],
            "combined_odds_range": [min_combined_odds, max_combined_odds],
            "legs_per_slip": [MIN_LEGS, MAX_LEGS],
            "unique_fixtures_across_slips": True,
            "same_event_multi_market_enabled": False,
            "excluded_football_team_names": sorted(EXCLUDED_FOOTBALL_TEAMS),
        },
        "warning": (
            "This is multi-bookmaker market consensus, not an independently validated prediction. "
            "Combined probabilities multiply marginal estimates under an unverified independence "
            "assumption. Sports without fresh mapped provider data cannot contribute selections. "
            "Every proposal requires human review; no bets are placed."
        ),
    }
