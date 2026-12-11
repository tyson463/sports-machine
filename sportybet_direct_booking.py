"""Free SportyBet Kenya non-staking share-code adapter (unofficial endpoint).

Strictly supports football 1X2 only. No credentials or stake operation are used.
The booking POST is single-attempt and is never automatically retried.
"""
from datetime import datetime, timezone
import json, os, re, time, unicodedata, urllib.error, urllib.parse, urllib.request

BASE_URL = os.getenv("SPORTYBET_API_BASE_URL", "https://www.sportybet.com").rstrip("/")
REGION = os.getenv("SPORTYBET_REGION", "ke").strip().lower()
TIMEOUT = 15
MIN_INTERVAL = 1.0
_last_request = 0.0


class SportyBetBookingError(RuntimeError):
    pass


def _request(path, *, payload=None, params=None):
    global _last_request
    delay = MIN_INTERVAL - (time.monotonic() - _last_request)
    if delay > 0:
        time.sleep(delay)
    url = BASE_URL + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    body = None if payload is None else json.dumps(payload).encode()
    headers = {
        "Accept": "application/json",
        "User-Agent": "SportsMachine/1.0 (+https://sports-machine-3.onrender.com)",
        "Current-Country": REGION.upper(),
    }
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers,
                                 method="GET" if body is None else "POST")
    _last_request = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as response:
            result = json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:250]
        raise SportyBetBookingError(f"SportyBet {REGION.upper()} HTTP {exc.code}: {detail}") from None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise SportyBetBookingError(f"SportyBet request failed: {type(exc).__name__}") from None
    if not isinstance(result, dict) or str(result.get("bizCode")) != "10000":
        raise SportyBetBookingError("SportyBet returned an unsuccessful or malformed response.")
    return result


def _events(payload):
    data = payload.get("data") or {}
    return [event for tournament in (data.get("tournaments") or [])
            for event in (tournament.get("events") or [])
            if isinstance(event, dict)]


def _fixtures():
    return _request(f"/api/{REGION}/factsCenter/pcUpcomingEvents", params={
        "sportId": "sr:sport:1", "marketId": "1,18,10,29", "pageSize": "100",
        "pageNum": "1", "todayGames": "false", "timeline": "720", "option": "1",
        "_t": str(int(time.time() * 1000)),
    })


def health_check():
    """Read-only regional check. Does not create a booking code."""
    payload = _fixtures()
    return {"ok": True, "region": REGION, "events_seen": len(_events(payload))}


def _norm(value):
    value = unicodedata.normalize("NFKD", str(value or "").casefold())
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value).split())


def _team_key(value):
    """Canonicalize a small set of common bookmaker display-name variants."""
    text = str(value or "").replace("'", "").replace("’", "").replace("`", "")
    key = _norm(text)
    aliases = {
        "az alkmaar": "az",
        "juventus turin": "juventus",
        "hapoel beer sheva": "hapoel beersheva",
        "hapoel beersheba": "hapoel beersheva",
        "sk sturm graz": "sturm graz",
    }
    return aliases.get(key, key)


def _kickoff_ms(value):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise SportyBetBookingError("Fixture kickoff must include a timezone.")
    return int(parsed.astimezone(timezone.utc).timestamp() * 1000)


def _event_for(leg, events):
    home, away = _team_key(leg.get("participant_a")), _team_key(leg.get("participant_b"))
    kickoff = _kickoff_ms(leg.get("kickoff"))
    matches = []
    for event in events:
        if _team_key(event.get("homeTeamName")) != home or _team_key(event.get("awayTeamName")) != away:
            continue
        try:
            start = int(event.get("estimateStartTime"))
        except (TypeError, ValueError):
            continue
        if abs(start - kickoff) <= 3 * 60 * 60 * 1000:
            matches.append(event)
    if len(matches) != 1:
        raise SportyBetBookingError(
            f"Fixture is not uniquely matched on SportyBet: {leg.get('participant_a')} vs {leg.get('participant_b')}."
        )
    return matches[0]


def _selection(leg, event):
    if _norm(leg.get("market")) not in {"1x2", "match result", "full time result"}:
        raise SportyBetBookingError("SportyBet direct provider currently supports football 1X2 only.")
    pick = _norm(leg.get("selection"))
    home, away = _norm(event.get("homeTeamName")), _norm(event.get("awayTeamName"))
    desired = "home" if pick in {home, "home", "home team", "1"} else (
        "away" if pick in {away, "away", "away team", "2"} else (
            "draw" if pick in {"draw", "tie", "x"} else None
        )
    )
    if desired is None:
        raise SportyBetBookingError("Selection does not exactly map to a SportyBet 1X2 outcome.")
    id_by_pick = {"home": "1", "draw": "2", "away": "3"}
    aliases = {
        "home": {"1", "home", "home win", home},
        "draw": {"x", "draw", "tie"},
        "away": {"2", "away", "away win", away},
    }
    found = []
    for market in event.get("markets") or []:
        if str(market.get("id")) != "1" and _norm(market.get("desc")) not in {
            "1x2", "match result", "full time result"
        }:
            continue
        if str(market.get("status", "0")).casefold() not in {"0", "active", "open"}:
            continue
        for outcome in market.get("outcomes") or []:
            label, oid = _norm(outcome.get("desc")), str(outcome.get("id") or "")
            if outcome.get("isActive") is False:
                continue
            if label in aliases[desired] or oid == id_by_pick[desired]:
                found.append((market, outcome))
    if len(found) != 1:
        raise SportyBetBookingError("SportyBet 1X2 outcome is missing, inactive, or ambiguous.")
    market, outcome = found[0]
    return {"eventId": str(event["eventId"]), "marketId": str(market["id"]),
            "specifier": str(market.get("specifier") or ""), "outcomeId": str(outcome["id"])}


def create_sportybet_booking_code(slip):
    legs = slip.get("legs")
    if not isinstance(legs, list) or len(legs) != 3:
        raise SportyBetBookingError("Exactly three selections are required.")
    for leg in legs:
        if _norm(leg.get("sport") or leg.get("sport_name") or "football") not in {
            "football", "soccer", "association football"
        }:
            raise SportyBetBookingError("SportyBet direct provider accepts football only.")
        if _norm(leg.get("market")) not in {"1x2", "match result", "full time result"}:
            raise SportyBetBookingError("SportyBet direct provider currently supports football 1X2 only.")
        if _kickoff_ms(leg.get("kickoff")) <= int(time.time() * 1000):
            raise SportyBetBookingError("Started fixtures cannot be booked.")
    if len({str(x.get("event_id")) for x in legs}) != 3:
        raise SportyBetBookingError("Three distinct fixtures are required.")

    events = _events(_fixtures())
    selections = [_selection(leg, _event_for(leg, events)) for leg in legs]

    # One write call only. Never retry this POST; a timeout may have created a code.
    booked = _request(f"/api/{REGION}/orders/share", payload={"selections": selections})
    data = booked.get("data") or {}
    code = str(data.get("shareCode") or "").strip()
    if not code:
        raise SportyBetBookingError("SportyBet returned no share code.")
    checked = _request(f"/api/{REGION}/orders/share/{urllib.parse.quote(code, safe='')}")
    checked_data = checked.get("data") or {}
    outcomes = checked_data.get("outcomes") or []
    unavailable = checked_data.get("unavailableOutcomes") or []
    if len(outcomes) != 3 or unavailable:
        raise SportyBetBookingError("SportyBet code did not pass exact-three-leg load-back verification.")
    return {"provider": "SportyBet Direct (unofficial endpoint)",
            "bookmaker": "SportyBet Kenya", "code": code, "verified": True,
            "total_odds": checked_data.get("totalOdds") or data.get("totalOdds"),
            "selection_count": 3}


if __name__ == "__main__":
    import sys
    if "--health-check" not in sys.argv:
        raise SystemExit("Only the read-only --health-check command is available.")
    try:
        result = health_check()
        print("enabled=true")
        print("status=ok")
        print(f"events_seen={result['events_seen']}")
    except Exception as exc:
        print("enabled=false")
        print("status=unavailable")
        print(f"detail={str(exc)[:250]}")
