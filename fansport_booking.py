"""FanSport booking-code adapter using the Manage Bet Codes API.

Creates a bookmaker-side share code only. It never places a wager or accesses a wallet.
"""
from datetime import datetime, timezone
import json
import re
import os
import urllib.error
import urllib.request

API_BASE = os.getenv("FANSPORT_BOOKING_API_BASE", "https://api.managebetcodes.app/v1").rstrip("/")
BOOKMAKER = "fansport"
BOOKMAKER_CANDIDATES = (
    ("fansport", "FanSport"),
    ("sportybet_ke", "SportyBet Kenya"),
    ("onexbet_ke", "1xBet Kenya"),
    ("sportpesa", "SportPesa"),
    ("betika", "Betika"),
    ("betpawa", "BetPawa"),
)


class FanSportBookingError(RuntimeError):
    pass


def _request(path, api_key, payload=None, timeout=25):
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Accept": "application/json", "X-API-Key": api_key}
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        API_BASE + path, data=body, headers=headers,
        method="GET" if body is None else "POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:500]
        raise FanSportBookingError(
            f"Manage Bet Codes API rejected {path} (HTTP {error.code}): {detail}"
        ) from None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        raise FanSportBookingError(f"Manage Bet Codes API request failed: {error}") from None
    if not isinstance(data, dict):
        raise FanSportBookingError("Manage Bet Codes API returned an invalid response.")
    return data


def _normal(value):
    return " ".join(str(value or "").casefold().replace("_", " ").replace("-", " ").replace("/", " ").split())


def _team_key(value):
    """Normalize verified display-name aliases without fuzzy team matching."""
    text = str(value or "").casefold()
    text = text.replace("`", "").replace("'", "").replace("’", "")
    text = re.sub(r"(?<=\w)\.(?=\w)", "", text)
    parts = re.sub(r"[^a-z0-9]+", " ", text).split()
    while parts and parts[0] in {"fc", "cf", "sk"}:
        parts.pop(0)
    suffixes = {"fc", "sc", "club", "cf", "afc", "fk", "ac", "cd", "sk"}
    while parts and parts[-1] in suffixes:
        parts.pop()
    # FanSport labels this Saudi club "Al-Faisaly Harmah"; other feeds
    # commonly use "Al-Faisaly FC" or "Al-Faisaly".
    if parts == ["al", "faisaly", "harmah"]:
        parts.pop()
    # Common official/display variants returned by the bookmaker catalogue.
    # Exact football club display aliases observed across data and bookmaker feeds.
    if parts in (["olympique", "marseille"], ["olympique", "de", "marseille"], ["marseille"]):
        parts = ["marseille"]
    if parts in (["rc", "celta", "de", "vigo"], ["celta", "de", "vigo"], ["celta", "vigo"], ["celta"]):
        parts = ["celta"]
    if parts == ["juventus", "turin"]:
        parts = ["juventus"]
    if parts == ["nec", "nijmegen"]:
        parts = ["nec"]
    if parts == ["az", "alkmaar"]:
        parts = ["az"]
    if parts == ["al", "draih"]:
        parts = ["diriyah"]
    if parts == ["al", "feiha"]:
        parts = ["al", "fayha"]
    if parts == ["ac", "omonia", "nicosia"]:
        parts = ["ac", "omonia"]
    if parts == ["celtic", "glasgow"]:
        parts = ["celtic"]
    return " ".join(parts)


def _market_aliases(market):
    key = _normal(market)
    aliases = {
        "1x2": {"1x2", "match result", "full time result"},
        "moneyline": {"moneyline", "match winner", "winner"},
        "match winner": {"moneyline", "match winner", "winner"},
        "totals": {"over under", "total", "totals"},
        "game totals": {"over under", "game totals", "total"},
        "match totals": {"over under", "match totals", "total"},
        "period totals": {"over under", "period totals", "total"},
        "both teams to score": {"both teams to score", "btts"},
        "spread": {"handicap", "spread", "point spread"},
        "asian handicap": {"asian handicap", "handicap"},
        "point spread": {"point spread", "spread", "handicap"},
        "double chance": {"double chance"},
    }
    return aliases.get(key, {key})


def _desired_outcome(leg):
    market = _normal(leg.get("market"))
    raw_selection = str(leg.get("selection") or "")
    # Slip display labels append the selected handicap (e.g. "Team (+1.5)").
    # Remove that suffix before resolving the bookmaker's home/away outcome;
    # the exact line is validated separately against the market point below.
    raw_selection = re.sub(r"\s*\([+-]?\s*\d+(?:\.\d+)?\)\s*$", "", raw_selection)
    selection = _normal(raw_selection)
    a = _normal(leg.get("participant_a"))
    b = _normal(leg.get("participant_b"))
    if market in {"totals", "game totals", "match totals", "period totals"}:
        if selection in {"over", "o"}:
            return "over"
        if selection in {"under", "u"}:
            return "under"
    if market in {"both teams to score"}:
        return "yes" if selection in {"yes", "y"} else "no" if selection in {"no", "n"} else selection
    if market in {"double chance"}:
        return {"1x": "1x", "12": "12", "x2": "x2"}.get(selection, selection)
    if selection in {a, "home", "home team", "1"}:
        return "home"
    if selection in {b, "away", "away team", "2"}:
        return "away"
    if selection in {"draw", "tie", "x"}:
        return "draw"
    return selection


def _find_market(leg, event, bookmaker_name="bookmaker"):
    aliases = _market_aliases(leg.get("market"))
    desired = _desired_outcome(leg)
    for market in event.get("markets", []):
        name = _normal(market.get("canonical_market") or market.get("name"))
        if name not in aliases:
            continue
        line = market.get("line")
        market_key = _normal(leg.get("market"))
        line_markets = {
            "totals", "over under", "game totals", "match totals",
            "period totals", "quarter totals", "spread", "spreads",
            "handicap", "asian handicap", "point spread", "run line",
            "puck line", "total games", "game handicap",
        }
        point = leg.get("point") if market_key in line_markets else None
        if point is not None:
            try:
                if float(line) != float(point):
                    continue
            except (TypeError, ValueError):
                continue
        for outcome in market.get("outcomes", []):
            value = _normal(outcome.get("canonical_outcome") or outcome.get("name"))
            candidates = {value}
            if value in {"1", "home team"} or value == _normal(event.get("home")):
                candidates.add("home")
            if value in {"2", "away team"} or value == _normal(event.get("away")):
                candidates.add("away")
            if value in {"x", "tie"}:
                candidates.add("draw")
            if desired in candidates and outcome.get("available", True) and outcome.get("key"):
                return {
                    "event_id": event["event_id"],
                    "home_team": event.get("home", leg["participant_a"]),
                    "away_team": event.get("away", leg["participant_b"]),
                    "odds": str(outcome.get("odds") or leg.get("odds")),
                    "key": outcome["key"],
                }
    available = []
    for market in event.get("markets", [])[:10]:
        outcomes = [
            _normal(outcome.get("canonical_outcome") or outcome.get("name"))
            for outcome in market.get("outcomes", [])[:5]
        ]
        available.append(
            f"{market.get('canonical_market') or market.get('name')}@{market.get('line')}:"
            + ",".join(outcomes)
        )
    raise FanSportBookingError(
        f"{bookmaker_name} does not expose requested market/selection for "
        f"{leg.get('participant_a')} vs {leg.get('participant_b')} "
        f"(market={leg.get('market')}, point={leg.get('point')}, "
        f"selection={leg.get('selection')}; available={available})."
    )



def _kenya_bookmaker_targets(api_key):
    """Discover only Kenya-capable targets with the full search/market/resolve/book path."""
    catalogue = _request("/bookmakers", api_key)
    items = catalogue.get("bookmakers", catalogue.get("data", []))
    if not isinstance(items, list):
        raise FanSportBookingError("Manage Bet Codes bookmaker catalogue has an invalid shape.")
    by_key = {
        str(item.get("key", "")).strip().lower(): item
        for item in items if isinstance(item, dict) and item.get("key")
    }
    preferred = [
        item.strip().lower()
        for item in os.getenv(
            "FANSPORT_MBC_BOOKMAKERS",
            ",".join(key for key, _ in BOOKMAKER_CANDIDATES),
        ).split(",") if item.strip()
    ]
    labels = dict(BOOKMAKER_CANDIDATES)
    # Keep preferred targets first, then discover additional Kenya-capable books.
    ordered_keys = list(dict.fromkeys(preferred + sorted(by_key)))
    targets = []
    for key in ordered_keys:
        item = by_key.get(key)
        if not item:
            continue
        countries = item.get("countries") or []
        if isinstance(countries, str):
            countries = [countries]
        country_codes = {
            str(country.get("code") or country.get("name") or country).strip().casefold()
            if isinstance(country, dict) else str(country).strip().casefold()
            for country in countries
        }
        kenya_capable = bool(country_codes.intersection({"ke", "kenya"})) or key.endswith("_ke") or key == "fansport"
        if not kenya_capable:
            continue
        if not all(item.get(flag) is True for flag in (
            "supports_book", "supports_search", "supports_markets", "supports_resolve"
        )):
            continue
        targets.append((key, str(item.get("name") or labels.get(key) or key)))
        if len(targets) >= 8:
            break
    if not targets:
        raise FanSportBookingError(
            "No configured bookmaker currently advertises Kenya support and all required code capabilities."
        )
    return targets


def _create_code_for_bookmaker(slip, api_key, bookmaker_key, bookmaker_name):
    """Search exact fixtures, resolve all 3 picks, and mint a verified bookmaker code."""
    legs = slip.get("legs")
    if not isinstance(legs, list) or len(legs) != 3:
        raise FanSportBookingError("Booking-code creation requires exactly three slip legs.")

    queries = []
    for leg in legs:
        kickoff = datetime.fromisoformat(str(leg["kickoff"]).replace("Z", "+00:00"))
        if kickoff.tzinfo is None or kickoff.utcoffset() is None:
            raise FanSportBookingError("A leg has no timezone-aware kickoff.")
        day = kickoff.astimezone(timezone.utc).date().isoformat()
        queries.append({
            "q": f"{leg['participant_a']} vs {leg['participant_b']}",
            "from": day,
            "to": day,
            "limit": 10,
        })

    search = _request("/events/search", api_key, {
        "bookmaker": bookmaker_key,
        "queries": queries,
        "include_markets": True,
        "include_unbookable": False,
        "detail": "agent",
    })
    results = search.get("results")
    if not isinstance(results, list) or len(results) != 3:
        raise FanSportBookingError(f"{bookmaker_name} fixture search did not return all three queries.")

    picks = []
    for leg, result in zip(legs, results):
        events = result.get("events", [])
        exact = [
            event for event in events
            if event.get("confidence") == "exact"
            and event.get("bookable") is True
            and _team_key(event.get("home")) == _team_key(leg["participant_a"])
            and _team_key(event.get("away")) == _team_key(leg["participant_b"])
        ]
        if len(exact) != 1:
            candidate_summary = [
                f"{event.get('home')} vs {event.get('away')} "
                f"(confidence={event.get('confidence')}, bookable={event.get('bookable')})"
                for event in events[:3]
            ]
            raise FanSportBookingError(
                f"{bookmaker_name} fixture match is not uniquely exact for "
                f"{leg['participant_a']} vs {leg['participant_b']} "
                f"(matched={len(exact)}; candidates={candidate_summary})."
            )
        picks.append(_find_market(leg, exact[0], bookmaker_name=bookmaker_name))

    resolved = _request("/resolve", api_key, {
        "bookmaker": bookmaker_key,
        "picks": picks,
        "strict": True,
        "accept_odds_change": False,
        "detail": "agent",
    })
    if resolved.get("status") != "ready" or resolved.get("summary", {}).get("resolved") != 3:
        raise FanSportBookingError(f"{bookmaker_name} could not resolve all three selections exactly.")

    booked = _request("/book", api_key, {
        "bookmaker": bookmaker_key,
        "plan_id": resolved.get("plan_id"),
        "strict": True,
        "accept_odds_change": False,
    })
    code = booked.get("code")
    if booked.get("success") is not True or booked.get("verified") is not True or not code:
        raise FanSportBookingError(f"{bookmaker_name} booking code was not verified by load-back.")
    return {
        "provider": "Manage Bet Codes",
        "bookmaker": bookmaker_name,
        "bookmaker_key": bookmaker_key,
        "code": str(code),
        "verified": True,
        "total_odds": booked.get("total_odds"),
        "picks": booked.get("picks", []),
    }


def create_fansport_booking_code(slip, api_key):
    """Try Kenya-capable bookmakers in order; return only a load-back-verified code.

    FanSport remains first. Failed fixture/market mappings cost no booking credits;
    stop immediately on authentication or account-credit/rate-limit errors.
    """
    if not api_key or not str(api_key).strip():
        raise FanSportBookingError("FANSPORT_MBC_API_KEY is not configured.")

    # A successful booking costs 2 credits. Read the account pools first so
    # the autonomous 15-minute workflow never burns searches when it cannot book.
    usage = _request("/usage?charges_limit=1&charges_offset=0", api_key)
    usage_data = usage.get("data", usage)
    regular_credits = usage_data.get("regular_credits", {})
    api_credits = usage_data.get("api_credits", {})
    charge_order = str(usage_data.get("charge_order") or "api_first").lower()
    try:
        regular_remaining = int(regular_credits["remaining"])
        api_remaining = int(api_credits.get("total_remaining", api_credits.get("remaining", 0)))
    except (KeyError, TypeError, ValueError):
        raise FanSportBookingError(
            "Manage Bet Codes credit balance could not be verified; booking skipped safely."
        ) from None
    if charge_order == "api_only":
        remaining = api_remaining
    elif charge_order == "plan_only":
        remaining = regular_remaining
    else:
        remaining = regular_remaining + api_remaining
    if remaining < 2:
        raise FanSportBookingError(
            f"Manage Bet Codes has {remaining} usable credit(s) remaining under {charge_order}; a verified code requires 2."
        )

    targets = _kenya_bookmaker_targets(api_key)
    failures = []
    for bookmaker_key, bookmaker_name in targets:
        try:
            return _create_code_for_bookmaker(
                slip, api_key, bookmaker_key, bookmaker_name
            )
        except FanSportBookingError as error:
            detail = str(error)
            failures.append(f"{bookmaker_name}: {detail[:350]}")
            if any(marker in detail for marker in ("HTTP 401", "HTTP 403", "HTTP 429", "credit(s) remaining", "credit balance could not be verified")):
                break
    if not failures:
        raise FanSportBookingError("No Manage Bet Codes bookmaker targets are configured.")
    raise FanSportBookingError(
        "No configured bookmaker produced a verified code. " + " | ".join(failures)
    )
