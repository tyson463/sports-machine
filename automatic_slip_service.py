"""Automated football slip proposals from fresh, multi-bookmaker 1X2 snapshots.

This is a market-consensus filter, not a validated prediction model. It never
places bets and deliberately returns no slips when the evidence is insufficient.
"""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from itertools import combinations
import json
import math
import statistics

MAX_QUOTE_AGE_MINUTES = 360
MAX_EVENT_HORIZON_HOURS = 72
MAX_BOOKMAKER_SNAPSHOT_SPREAD_MINUTES = 15
MIN_BOOKMAKERS = 3
MIN_WIN_PROBABILITY = 0.55
MIN_LEG_ODDS = 1.20
MAX_LEG_ODDS = 2.20
MIN_COMBINED_ODDS = 2.50
MAX_COMBINED_ODDS = 3.00
MIN_LEGS = 2
MAX_LEGS = 4
MAX_SLIPS = 10
MAX_COMBINATIONS = 20000

# Explicit exclusions for Ukrainian clubs. The Odds API event payload does not
# expose reliable participant-country metadata, so this is a conservative
# named-team guard in addition to excluding any mapped Ukrainian competition.
EXCLUDED_TEAM_NAMES = {
    "shakhtar donetsk", "dynamo kyiv", "dynamo kiev",
    "polissya zhytomyr", "kryvbas kryvyi rih", "krivbas kryvyi rih",
    "zorya luhansk", "oleksandriya", "rukh lviv", "kolos kovalivka",
    "veres rivne", "karpaty lviv", "vorskla poltava",
    "chornomorets odesa", "chernomorets odessa",
}


def _parse_time(value):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamps must include a timezone")
    return parsed.astimezone(timezone.utc)


def _normalise_name(value):
    return " ".join(str(value).strip().casefold().split())


def _load_payload(row):
    payload = row["payload_json"] if isinstance(row, dict) else row[0]
    return json.loads(payload)


def _event_map(connection, now, horizon_hours):
    rows = connection.execute(
        "SELECT payload_json FROM sport_event_observations WHERE sport = ?",
        ("football",),
    ).fetchall()
    latest = {}
    for row in rows:
        event = _load_payload(row)
        event_id = event.get("event_id")
        if not event_id:
            continue
        observed = event.get("source_observed_at")
        if not observed:
            continue
        try:
            observed_at = _parse_time(observed)
            kickoff = _parse_time(event["start_time"])
        except (KeyError, TypeError, ValueError):
            continue
        if event.get("status") != "scheduled" or kickoff <= now:
            continue
        if kickoff > now + timedelta(hours=horizon_hours):
            continue
        previous = latest.get(event_id)
        if previous is None or observed_at > previous[0]:
            latest[event_id] = (observed_at, event)
    return {event_id: pair[1] for event_id, pair in latest.items()}


def _quote_groups(connection, now, max_age_minutes):
    cutoff = (now - timedelta(minutes=max_age_minutes)).isoformat()
    rows = connection.execute(
        """SELECT payload_json FROM sport_market_quotes
        WHERE sport = ? AND market = ? AND provider = ? AND captured_at >= ?""",
        ("football", "1x2", "the_odds_api", cutoff),
    ).fetchall()
    grouped = defaultdict(lambda: defaultdict(dict))
    for row in rows:
        quote = _load_payload(row)
        bookmaker = quote.get("bookmaker")
        if not bookmaker or quote.get("point") is not None:
            continue
        try:
            odds = float(quote["odds"])
            captured = _parse_time(quote["captured_at"])
        except (KeyError, TypeError, ValueError):
            continue
        if not math.isfinite(odds) or odds <= 1 or captured > now:
            continue
        event_id = quote.get("event_id")
        selection = _normalise_name(quote.get("selection", ""))
        if not event_id or not selection:
            continue
        key = (bookmaker, selection)
        previous = grouped[event_id][key[0]].get(key[1])
        if previous is None or captured > previous[0]:
            grouped[event_id][bookmaker][selection] = (captured, odds, quote)
    return grouped


def _candidate_for_event(event, bookmaker_quotes, now, *, min_bookmakers=MIN_BOOKMAKERS):
    home = event.get("participant_a")
    away = event.get("participant_b")
    if not home or not away:
        return None
    if {_normalise_name(home), _normalise_name(away)} & EXCLUDED_TEAM_NAMES:
        return None
    names = {
        "home": _normalise_name(home),
        "away": _normalise_name(away),
        "draw": "draw",
    }
    bookmaker_probabilities = []
    bookmaker_prices = defaultdict(list)
    accepted_books = []
    for bookmaker, outcomes in bookmaker_quotes.items():
        if not all(name in outcomes for name in names.values()):
            continue
        selected = [outcomes[names[key]] for key in ("home", "draw", "away")]
        timestamps = [item[0] for item in selected]
        if (max(timestamps) - min(timestamps)).total_seconds() > MAX_BOOKMAKER_SNAPSHOT_SPREAD_MINUTES * 60:
            continue
        ages = [(now - timestamp).total_seconds() for timestamp in timestamps]
        if any(age < 0 or age > MAX_QUOTE_AGE_MINUTES * 60 for age in ages):
            continue
        inverse = [1 / item[1] for item in selected]
        total = sum(inverse)
        if total <= 0:
            continue
        bookmaker_probabilities.append({
            "home": inverse[0] / total,
            "draw": inverse[1] / total,
            "away": inverse[2] / total,
        })
        for key, item in zip(("home", "draw", "away"), selected):
            bookmaker_prices[key].append(item[1])
        accepted_books.append(bookmaker)
    if len(accepted_books) < min_bookmakers:
        return None

    consensus = {
        side: statistics.mean(item[side] for item in bookmaker_probabilities)
        for side in ("home", "draw", "away")
    }
    # The automated first release only proposes outright home/away wins.
    side = max(("home", "away"), key=lambda item: consensus[item])
    probability = consensus[side]
    odds = statistics.median(bookmaker_prices[side])
    if probability < MIN_WIN_PROBABILITY or not MIN_LEG_ODDS <= odds <= MAX_LEG_ODDS:
        return None

    kickoff = _parse_time(event["start_time"])
    return {
        "event_id": event["event_id"],
        "competition_id": event["competition_id"],
        "home_team": home,
        "away_team": away,
        "kickoff": kickoff.isoformat(),
        "selection": home if side == "home" else away,
        "selection_side": side,
        "market": "1x2",
        "odds": round(odds, 4),
        "market_consensus_probability": round(probability, 6),
        "bookmaker_count": len(accepted_books),
        "bookmakers": sorted(accepted_books),
        "latest_quote_at": max(
            item[0] for outcomes in bookmaker_quotes.values()
            for item in outcomes.values()
        ).isoformat(),
        "probability_source": "mean_no_vig_bookmaker_consensus",
        "model_validation": "not_claimed",
    }


def build_automatic_football_slips(
    connection, *, now=None, max_quote_age_minutes=MAX_QUOTE_AGE_MINUTES,
    horizon_hours=MAX_EVENT_HORIZON_HOURS, min_bookmakers=MIN_BOOKMAKERS,
    min_combined_odds=MIN_COMBINED_ODDS, max_combined_odds=MAX_COMBINED_ODDS,
):
    """Build deterministic daily slip proposals using only fresh 1X2 consensus."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must include a timezone")
    if not isinstance(max_quote_age_minutes, int) or max_quote_age_minutes < 1:
        raise ValueError("max_quote_age_minutes must be a positive integer")
    if not isinstance(horizon_hours, int) or horizon_hours < 1:
        raise ValueError("horizon_hours must be a positive integer")
    if not isinstance(min_bookmakers, int) or min_bookmakers < 2:
        raise ValueError("min_bookmakers must be at least 2")
    if (not math.isfinite(float(min_combined_odds))
            or not math.isfinite(float(max_combined_odds))
            or min_combined_odds <= 1 or max_combined_odds < min_combined_odds):
        raise ValueError("combined odds bounds are invalid")
    now = now.astimezone(timezone.utc)

    events = _event_map(connection, now, horizon_hours)
    quote_groups = _quote_groups(connection, now, max_quote_age_minutes)
    candidates = []
    for event_id, event in events.items():
        candidate = _candidate_for_event(
            event, quote_groups.get(event_id, {}), now, min_bookmakers=min_bookmakers
        )
        if candidate and candidate["bookmaker_count"] >= min_bookmakers:
            candidates.append(candidate)
    candidates.sort(key=lambda item: (
        -item["market_consensus_probability"],
        item["odds"],
        item["kickoff"],
        item["event_id"],
    ))

    # Retire this legacy builder: its only market is football 1X2 and it has no
    # independently validated probability model. Keep candidates for diagnostics,
    # but fail closed rather than publishing more outright-winner slips.
    return {
        "status": "retired_1x2_only" if candidates else "no_qualifying_slips",
        "generated_at": now.isoformat(),
        "date_utc": now.date().isoformat(),
        "candidate_count": len(candidates),
        "eligible_slip_count": 0,
        "filters": {
            "market": "football 1X2",
            "automatic_publication_enabled": False,
            "retirement_reason": "1X2-only bookmaker consensus is not a validated prediction",
            "minimum_bookmakers_per_event": min_bookmakers,
            "maximum_quote_age_minutes": max_quote_age_minutes,
            "event_horizon_hours": horizon_hours,
            "unique_fixtures_across_slips": True,
        },
        "candidate_pool": candidates,
        "slips": [],
        "automated_bet_placement": False,
        "warning": "Legacy 1X2 candidates are diagnostics only. Use the multi-market builder; no 1X2 slips are generated.",
    }

    slips = []
    evaluated = 0
    for size in range(MIN_LEGS, min(MAX_LEGS, len(candidates)) + 1):
        for legs in combinations(candidates, size):
            evaluated += 1
            if evaluated > MAX_COMBINATIONS:
                break
            combined_odds = math.prod(leg["odds"] for leg in legs)
            if not min_combined_odds <= combined_odds <= max_combined_odds:
                continue
            combined_probability = math.prod(
                leg["market_consensus_probability"] for leg in legs
            )
            slips.append({
                "slip_number": 0,
                "leg_count": size,
                "combined_odds": round(combined_odds, 4),
                "estimated_probability": round(combined_probability, 6),
                "probability_method": "market_consensus_product_assuming_independence",
                "legs": list(legs),
                "status": "proposed",
                "approval_required": True,
                "automated_bet_placement": False,
            })
        if evaluated > MAX_COMBINATIONS:
            break
    slips.sort(key=lambda item: (
        -item["estimated_probability"],
        -item["combined_odds"],
        [leg["event_id"] for leg in item["legs"]],
    ))
    # Keep the published shortlist fixture-disjoint: one match cannot appear
    # in multiple proposed slips, avoiding repeated exposure across the set.
    distinct_slips = []
    used_event_ids = set()
    for slip in slips:
        event_ids = {leg["event_id"] for leg in slip["legs"]}
        if event_ids & used_event_ids:
            continue
        distinct_slips.append(slip)
        used_event_ids.update(event_ids)
        if len(distinct_slips) >= MAX_SLIPS:
            break
    slips = distinct_slips
    for index, slip in enumerate(slips, 1):
        slip["slip_number"] = index

    return {
        "status": "proposed" if slips else "no_qualifying_slips",
        "generated_at": now.isoformat(),
        "date_utc": now.date().isoformat(),
        "candidate_count": len(candidates),
        "eligible_slip_count": len(slips),
        "filters": {
            "market": "football 1X2",
            "minimum_bookmakers_per_event": min_bookmakers,
            "maximum_quote_age_minutes": max_quote_age_minutes,
            "event_horizon_hours": horizon_hours,
            "minimum_market_consensus_win_probability": MIN_WIN_PROBABILITY,
            "single_selection_per_event": True,
            "unique_fixtures_across_slips": True,
            "excluded_team_names": sorted(EXCLUDED_TEAM_NAMES),
            "combined_odds_range": [min_combined_odds, max_combined_odds],
            "legs_per_slip": [MIN_LEGS, MAX_LEGS],
        },
        "candidate_pool": candidates,
        "slips": slips,
        "automated_bet_placement": False,
        "warning": (
            "These are market-derived proposals, not independently validated predictions. "
            "Bookmaker consensus is not proof of value. Combined probabilities multiply "
            "leg estimates under an independence assumption. No wagers are placed."
        ),
    }
