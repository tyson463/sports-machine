"""BetPawa Kenya public betslip share-code adapter.

Uses public prematch catalogue endpoints only. It does not log in, use a wallet,
place a wager, or accept customer credentials. The booking POST is never retried.
Because BetPawa does not publish a stable developer contract for these routes,
the adapter remains opt-in until a live Kenya load-back test succeeds.
"""
from datetime import datetime, timezone
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import unicodedata

BASE_URL = os.getenv("BETPAWA_KE_BASE_URL", "https://ke.betpawa.com/api/sportsbook").rstrip("/")
BRAND = os.getenv("BETPAWA_KE_BRAND", "betpawa-kenya")
LANGUAGE = os.getenv("BETPAWA_LANGUAGE", "en")
TIMEOUT = 20
KICKOFF_TOLERANCE_SECONDS = 3 * 60 * 60


class BetPawaBookingError(RuntimeError):
    pass


def _request(method, path, payload=None):
    url = BASE_URL + "/" + path.lstrip("/")
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "x-pawa-brand": BRAND,
        "x-pawa-language": LANGUAGE,
        "deviceType": "desktop",
        "traceId": "sports-machine-" + str(time.time_ns()),
        "User-Agent": "SportsMachine/1.0",
    }
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise BetPawaBookingError("BetPawa Kenya %s HTTP %s: %s" % (path.split("?")[0], exc.code, detail)) from None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise BetPawaBookingError("BetPawa request failed: %s" % type(exc).__name__) from None
    if not isinstance(result, dict):
        raise BetPawaBookingError("BetPawa returned an invalid response.")
    return result


def health_check():
    """Read-only Kenya API probe; never creates a booking code."""
    payload = _request("GET", "v4/categories/list/2?withRegions=true&onlyMeta=false")
    if not isinstance(payload, dict) or not any(
        key in payload for key in ("withRegions", "id", "name")
    ):
        raise BetPawaBookingError("BetPawa Kenya category catalogue response is invalid.")
    probe_error = None
    for version in ("v3", "v2"):
        try:
            response = _request("GET", version + "/search?" + urllib.parse.urlencode({"name": "Manchester"}))
            if isinstance(response.get("events"), list):
                return {"ok": True, "brand": BRAND, "catalogue": "football", "search_api": version}
        except BetPawaBookingError as exc:
            probe_error = exc
    raise BetPawaBookingError("BetPawa Kenya fixture-search API is unavailable: " + str(probe_error or "invalid response"))


def _normal(value):
    value = unicodedata.normalize("NFKD", str(value or "").casefold())
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value).split())


def _team_key(value):
    key = _normal(value)
    tokens = key.split()
    # Strip common club prefixes as well as suffixes. The upstream event
    # identity normalizer already handles these; BetPawa search must use the
    # same semantics or valid fixtures are rejected before quote comparison.
    prefixes = {"fc", "afc", "cf", "sc", "sv", "hc", "bk", "bc", "club", "tsg", "ssc"}
    suffixes = {"fc", "cf", "sc", "afc", "bc", "cfc", "club", "football", "team"}
    while tokens and tokens[0] in prefixes:
        tokens.pop(0)
    while tokens and tokens[-1] in suffixes:
        tokens.pop()
    key = " ".join(tokens)
    aliases = {
        "manchester united": "man utd",
        "manchester city": "man city",
        "paris saint germain": "psg",
        "paris sg": "psg",
        "internazionale": "inter",
        "inter milan": "inter",
        "inter milano": "inter",
        "lazio rome": "lazio",
        "us lecce": "lecce",
        "as roma": "roma",
        "atletico madrid": "atletico",
        "atletico de madrid": "atletico",
        "hapoel be er sheva": "hapoel beer sheva",
        "hapoel beer sheva": "hapoel beer sheva",
        "juventus turin": "juventus",
        "juventus fc": "juventus",
        "sk sturm graz": "sturm graz",
        "sturm graz": "sturm graz",
        "az": "az alkmaar",
        "real betis seville": "real betis",
        "real betis": "real betis",
        "betis": "real betis",
        "1 fc cologne": "koln",
        "1 fc koln": "koln",
        "frosinone calcio": "frosinone",
        "frosinone": "frosinone",
        "real racing club de santander": "racing santander",
        "racing de santander": "racing santander",
        "hamburger sv": "hamburg",
        "schalke 04": "schalke",
        "fc schalke 04": "schalke",
        "deportivo alaves": "alaves",
        "udinese calcio": "udinese",
        "levante ud": "levante",
        "cagliari calcio": "cagliari",
        "fc augsburg": "augsburg",
        "fc koln": "koln",
        "cologne": "koln",
        "koln": "koln",
        "sc paderborn 07": "paderborn",
        "paderborn 07": "paderborn",
        "paderborn": "paderborn",
        "sv 07 elversberg": "elversberg",
        "07 elversberg": "elversberg",
        "elversberg": "elversberg",
        "vfb stuttgart": "stuttgart",
        "stuttgart": "stuttgart",
        "newcastle united": "newcastle",
        "newcastle": "newcastle",
        "sassuolo calcio": "sassuolo",
        "sassuolo": "sassuolo",
        "parma calcio": "parma",
        "fsv mainz": "mainz",
        "brighton hove albion": "brighton",
        "espanyol barcelona": "espanyol",
        "tottenham hotspur": "tottenham",
        "real sociedad san sebastian": "real sociedad",
        "acf fiorentina": "fiorentina",
        "ac monza": "monza",
        "rc celta de vigo": "celta",
        "ca osasuna": "osasuna",
        "fc barcelona": "barcelona",
        "barcelona": "barcelona",
        "borussia m gladbach": "borussia monchengladbach",
        "borussia monchengladbach": "borussia monchengladbach",
    }
    return aliases.get(key, key)


def _kickoff(value):
    if isinstance(value, (int, float)):
        number = float(value)
        return number / 1000 if number > 10_000_000_000 else number
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise BetPawaBookingError("Fixture kickoff must include a timezone.")
    return parsed.astimezone(timezone.utc).timestamp()


def _event_teams(event):
    home = event.get("home") or event.get("homeTeamName")
    away = event.get("away") or event.get("awayTeamName")
    if isinstance(event.get("homeTeam"), dict):
        home = event["homeTeam"].get("name") or home
    if isinstance(event.get("awayTeam"), dict):
        away = event["awayTeam"].get("name") or away
    competitors = event.get("competitors") or event.get("participants") or []
    if (not home or not away) and len(competitors) >= 2:
        for row in competitors:
            if not isinstance(row, dict):
                continue
            side = _normal(row.get("qualifier") or row.get("position") or row.get("type"))
            name = row.get("name")
            if side == "1" or "home" in side:
                home = name
            elif side == "2" or "away" in side:
                away = name
    if not home or not away:
        title = str(event.get("name") or event.get("eventName") or event.get("matchName") or "")
        parts = re.split(r"\s+(?:vs?\.?|v)\s+|\s+-\s+", title, maxsplit=1, flags=re.IGNORECASE)
        if len(parts) == 2:
            home = home or parts[0]
            away = away or parts[1]
    return str(home or ""), str(away or "")


def _event_start(event):
    for key in ("startTime", "start_time", "startAt", "kickoff", "estimateStartTime"):
        if event.get(key) is not None:
            try:
                return _kickoff(event[key])
            except (ValueError, TypeError, BetPawaBookingError):
                continue
    return None


def _search_events(leg):
    if _normal(leg.get("sport") or leg.get("sport_name") or "football") not in {
        "football", "soccer", "association football"
    }:
        raise BetPawaBookingError("BetPawa direct adapter currently supports football only.")
    found = {}
    errors = []
    for term in (str(leg["participant_a"]), str(leg["participant_b"])):
        response = None
        for version in ("v3", "v2"):
            try:
                response = _request("GET", version + "/search?" + urllib.parse.urlencode({"name": term}))
                if isinstance(response.get("events"), list):
                    break
            except BetPawaBookingError as exc:
                errors.append(str(exc))
                response = None
        if not isinstance(response, dict) or not isinstance(response.get("events"), list):
            raise BetPawaBookingError("BetPawa fixture search failed: " + (errors[-1] if errors else "invalid response"))
        for event in response.get("events") or []:
            if isinstance(event, dict) and event.get("id") is not None:
                found[str(event["id"])] = event
    home_wanted = _team_key(leg["participant_a"])
    away_wanted = _team_key(leg["participant_b"])
    wanted_start = _kickoff(leg["kickoff"])
    matches = []
    diagnostics = []
    for event in found.values():
        home, away = _event_teams(event)
        start = _event_start(event)
        diagnostics.append("%s [%s vs %s @ %s]" % (
            event.get("id"), home or event.get("name") or "?",
            away or "?", event.get("startTime") or event.get("start_time") or "?"
        ))
        if (_team_key(home) == home_wanted and _team_key(away) == away_wanted
                and start is not None
                and abs(start - wanted_start) <= KICKOFF_TOLERANCE_SECONDS):
            matches.append(event)
    if len(matches) != 1:
        raise BetPawaBookingError(
            "BetPawa fixture is not uniquely matched: %s vs %s (matches=%s); candidates: %s." %
            (leg["participant_a"], leg["participant_b"], len(matches), "; ".join(diagnostics[:8]))
        )
    return matches[0]


def _market_key(value):
    key = _normal(value)
    aliases = {
        "1x2": "match result",
        "full time result": "match result",
        "winner": "match result",
        "moneyline": "match result",
        "both teams to score": "both teams to score",
        "btts": "both teams to score",
        "over under": "total",
        "totals": "total",
        "match totals": "total",
        "total goals": "total",
        "asian handicap": "handicap",
        "spread": "handicap",
        "point spread": "handicap",
    }
    if key.startswith("1x2"):
        return "match result"
    if key.startswith("both teams to score") or key.startswith("btts"):
        return "both teams to score"
    if key.startswith("over under") or key.startswith("total goals"):
        return "total"
    return aliases.get(key, key)


def _betpawa_market_id(leg):
    market = _market_key(leg.get("market"))
    if market == "match result":
        return "3743"
    if market == "double chance":
        return "4693"
    if market == "draw no bet":
        return "4703"
    if market == "both teams to score":
        return "3795"
    if market == "total":
        try:
            line = float(leg.get("point"))
        except (TypeError, ValueError):
            return None
        return {1.5: "5000", 2.5: "5006", 3.5: "5003", 4.5: "4958"}.get(line)
    return None


def _wanted_outcome(leg):
    market = _market_key(leg.get("market"))
    selection = _normal(leg.get("selection"))
    home = _normal(leg.get("participant_a"))
    away = _normal(leg.get("participant_b"))
    if market == "match result":
        if selection in {home, "home", "home win", "1"}:
            return "1"
        if selection in {away, "away", "away win", "2"}:
            return "2"
        if selection in {"draw", "tie", "x"}:
            return "x"
    if market == "double chance":
        if selection in {"1x", "home or draw"}:
            return "1x"
        if selection in {"12", "home or away"}:
            return "12"
        if selection in {"x2", "draw or away"}:
            return "x2"
    if market == "draw no bet":
        if selection in {home, "home", "home win", "1"}:
            return "1"
        if selection in {away, "away", "away win", "2"}:
            return "2"
    if market == "both teams to score":
        if selection in {"yes", "y"}:
            return "yes"
        if selection in {"no", "n"}:
            return "no"
    if market == "total":
        if selection in {"over", "o"}:
            return "over"
        if selection in {"under", "u"}:
            return "under"
    if market == "handicap":
        return selection
    raise BetPawaBookingError("Unsupported BetPawa market/selection: %s / %s." %
                              (leg.get("market"), leg.get("selection")))


def _market_rows(event):
    last_error = None
    for version in ("v4", "v3"):
        try:
            response = _request("GET", version + "/events/" + urllib.parse.quote(str(event["id"]), safe=""))
            rows = response.get("markets")
            if isinstance(rows, list):
                return rows
            last_error = "BetPawa event response has no market catalogue."
        except BetPawaBookingError as exc:
            last_error = str(exc)
    raise BetPawaBookingError(last_error or "BetPawa event market lookup failed.")


def _resolve_price(leg, event):
    wanted_market = _market_key(leg.get("market"))
    wanted_market_id = _betpawa_market_id(leg)
    wanted_outcome = _wanted_outcome(leg)
    matches = []
    seen_markets = []
    for market in _market_rows(event):
        market_type = market.get("marketType") or {}
        market_id = str(market_type.get("id") or market.get("marketTypeId") or "")
        name = market_type.get("name") or market.get("name") or market.get("marketName")
        seen_markets.append(market_id + ":" + str(name or ""))
        if wanted_market_id and market_id:
            if market_id != wanted_market_id:
                continue
        elif _market_key(name) != wanted_market:
            continue
        for row in market.get("row") or market.get("rows") or []:
            handicap = row.get("handicap")
            if leg.get("point") is not None and wanted_market == "total":
                try:
                    actual_line = float(handicap) / 4 if abs(float(handicap)) > 4 else float(handicap)
                    if actual_line != float(leg["point"]):
                        continue
                except (TypeError, ValueError):
                    continue
            for price in row.get("prices") or []:
                outcome = _normal(price.get("name") or price.get("outcome"))
                aliases = {
                    "1": {"1", "home", "home win"},
                    "x": {"x", "draw", "tie"},
                    "2": {"2", "away", "away win"},
                    "1x": {"1x", "home or draw"},
                    "12": {"12", "home or away"},
                    "x2": {"x2", "draw or away"},
                    "yes": {"yes", "y"},
                    "no": {"no", "n"},
                    "over": {"over", "o"},
                    "under": {"under", "u"},
                }
                if outcome not in aliases.get(wanted_outcome, {wanted_outcome}):
                    continue
                if price.get("suspended") or price.get("available") is False:
                    continue
                price_id = price.get("id") or price.get("priceId")
                odds = price.get("odds")
                if price_id is not None and odds is not None and float(odds) > 1:
                    matches.append({"id": str(price_id), "odds": float(odds)})
    if len(matches) != 1:
        raise BetPawaBookingError(
            "BetPawa market/outcome is missing or ambiguous for %s vs %s; requested market %s/%s; available markets: %s." %
            (leg.get("participant_a"), leg.get("participant_b"), wanted_market, wanted_market_id,
             ", ".join(seen_markets[:20]))
        )
    return matches[0]


def _readback_rows(response):
    rows = []
    for item in response.get("items") or []:
        if not isinstance(item, dict):
            continue
        for selection in item.get("selections") or []:
            if isinstance(selection, dict):
                rows.append(selection)
    return rows


def _readback_market_ids(rows):
    ids = []
    for selection in rows:
        market = selection.get("market") or {}
        value = market.get("typeId") or market.get("id")
        if value is not None:
            ids.append(str(value))
    return ids


def create_betpawa_kenya_booking_code(slip):
    """Create one Kenya share code, then require a three-selection market-type load-back."""
    legs = slip.get("legs")
    if not isinstance(legs, list) or len(legs) != 3:
        raise BetPawaBookingError("BetPawa code generation requires exactly three legs.")
    now = time.time()
    if len({str(leg.get("event_id") or (leg.get("participant_a"), leg.get("participant_b")))
            for leg in legs}) != 3:
        raise BetPawaBookingError("Three distinct fixtures are required.")
    selections = []
    odds = []
    for leg in legs:
        if _kickoff(leg.get("kickoff")) <= now:
            raise BetPawaBookingError("Started fixtures cannot be booked.")
        event = _search_events(leg)
        price = _resolve_price(leg, event)
        selections.append(price["id"])
        odds.append(price["odds"])

    # This is a write operation. Never retry it automatically after timeout/HTTP failure.
    try:
        booked = _request("POST", "v3/booking-number", {
            "selections": {
                "selections": [{
                    "type": "COMBO",
                    "selections": selections,
                }]
            }
        })
    except Exception as exc:
        raise BetPawaBookingError(
            "BetPawa booking write attempted; outcome may be unknown and must not be retried immediately: " + str(exc)
        ) from None
    code = str(booked.get("code") or "").strip()
    if not code:
        raise BetPawaBookingError(
            "BetPawa booking write attempted but returned no code; outcome may be unknown and must not be retried immediately."
        )

    try:
        checked = _request("GET", "v3/booking-number/" + urllib.parse.quote(code, safe=""))
    except Exception as exc:
        raise BetPawaBookingError(
            "BetPawa booking write attempted but load-back failed; do not retry immediately: " + str(exc)
        ) from None
    returned_rows = _readback_rows(checked)
    returned_market_ids = _readback_market_ids(returned_rows)
    expected_market_ids = [_betpawa_market_id(leg) for leg in legs]
    if (len(returned_rows) != 3 or len(returned_market_ids) != 3
            or sorted(returned_market_ids) != sorted(expected_market_ids)):
        sample = [{
            "market": selection.get("market"),
            "selectionInfo": selection.get("selectionInfo"),
        } for selection in returned_rows[:3]]
        raise BetPawaBookingError(
            "BetPawa booking write attempted but exact load-back verification failed; "
            "expected_market_ids=%s returned_market_ids=%s selection_count=%s selection_sample=%s. "
            "Do not retry immediately." %
            (expected_market_ids, returned_market_ids, len(returned_rows),
             json.dumps(sample, ensure_ascii=False, default=str)[:1400])
        )
    total = 1.0
    for odd in odds:
        total *= odd
    return {
        "provider": "BetPawa Kenya Direct",
        "bookmaker": "BetPawa Kenya",
        "bookmaker_key": "betpawa_ke",
        "code": code,
        "verified": True,
        "selection_count": 3,
        "total_odds": round(total, 4),
        "target_url": "https://ke.betpawa.com/?bookingCode=" + urllib.parse.quote(code, safe=""),
    }


if __name__ == "__main__":
    import sys
    if "--health-check" not in sys.argv:
        raise SystemExit("Only the read-only --health-check command is available.")
    try:
        result = health_check()
        print("enabled=true")
        print("status=ok")
        print("catalogue=" + str(result["catalogue"]))
        print("search_api=" + str(result["search_api"]))
    except Exception as exc:
        print("enabled=false")
        print("status=unavailable")
        print("detail=" + str(exc)[:250], file=sys.stderr)
