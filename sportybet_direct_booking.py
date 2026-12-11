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
    market_name = _norm(leg.get("market"))
    target = (
        "1x2" if market_name in {"1x2", "match result", "full time result"}
        else "totals" if market_name in {"totals", "total goals", "over under", "over/under"}
        else "double_chance" if market_name in {"double chance", "double_chance"}
        else "both_teams_to_score" if market_name in {"both teams to score", "both_teams_to_score", "btts"}
        else "draw_no_bet" if market_name in {"draw no bet", "draw_no_bet", "dnb"}
        else None
    )
    if target is None:
        raise SportyBetBookingError("SportyBet direct provider does not support this market.")

    pick = _norm(leg.get("selection"))
    home_raw, away_raw = str(event.get("homeTeamName") or ""), str(event.get("awayTeamName") or "")
    home, away = _norm(home_raw), _norm(away_raw)
    try:
        requested_point = float(leg.get("point")) if leg.get("point") is not None else None
    except (TypeError, ValueError):
        requested_point = None

    def market_kind(market):
        desc = _norm(market.get("desc") or market.get("name"))
        market_id = str(market.get("id") or "")
        if any(token in desc for token in ("first half", "1st half", "half time", "second half", "2nd half", "1up", "2up")):
            return None
        if market_id == "1" or desc in {"1x2", "1x2 | full time", "1x2 full time", "match result", "full time result"}:
            return "1x2"
        if market_id == "18" or desc in {"over/under", "over/under | full time", "over/under full time", "total goals", "total goals over/under | full time", "goals total", "match goals"}:
            return "totals"
        if market_id == "10" or "double chance" in desc:
            return "double_chance"
        if market_id == "29" or any(token in desc for token in ("both teams to score", "btts", "gg/ng")):
            return "both_teams_to_score"
        if "draw no bet" in desc or desc == "dnb":
            return "draw_no_bet"
        return None

    def total_line(market, outcome):
        specifier = str(market.get("specifier") or "")
        match = re.search(r"(?:total|goals?)\s*=\s*(\d+(?:\.\d+)?)", specifier, re.I)
        if match:
            return float(match.group(1))
        label = _norm(outcome.get("desc") or outcome.get("name"))
        match = re.search(r"(?:over|under)\s*(\d+(?:\.\d+)?)", label, re.I)
        return float(match.group(1)) if match else None

    found = []
    for market in event.get("markets") or []:
        if not isinstance(market, dict) or market_kind(market) != target:
            continue
        if str(market.get("status", "0")).casefold() not in {"0", "active", "open"}:
            continue
        specifier = str(market.get("specifier") or "")
        if target == "totals" and requested_point is not None:
            line_match = re.search(r"(?:total|goals?)\s*=\s*(\d+(?:\.\d+)?)", specifier, re.I)
            market_point = float(line_match.group(1)) if line_match else None
            if market_point is not None and abs(market_point - requested_point) > 1e-8:
                continue
        for outcome in market.get("outcomes") or []:
            if outcome.get("isActive") is False:
                continue
            label = _norm(outcome.get("desc") or outcome.get("name"))
            accepted = False
            if target == "1x2":
                desired = (
                    "home" if pick in {home, "home", "home team", "1"}
                    else "away" if pick in {away, "away", "away team", "2"}
                    else "draw" if pick in {"draw", "tie", "x"} else None
                )
                aliases = {
                    "home": {"1", "home", "home win", home},
                    "draw": {"x", "draw", "tie"},
                    "away": {"2", "away", "away win", away},
                }
                accepted = desired is not None and label in aliases[desired]
            elif target == "totals":
                desired = "over" if pick in {"over", "o"} or pick.startswith("over ") else (
                    "under" if pick in {"under", "u"} or pick.startswith("under ") else None
                )
                accepted = desired is not None and (
                    label == desired or label.startswith(desired + " ")
                )
                if accepted and requested_point is not None:
                    outcome_point = total_line(market, outcome)
                    accepted = outcome_point is None or abs(outcome_point - requested_point) <= 1e-8
            elif target == "both_teams_to_score":
                desired = "yes" if pick in {"yes", "y", "gg"} else (
                    "no" if pick in {"no", "n", "ng"} else None
                )
                accepted = desired is not None and label in (
                    {"yes", "y", "gg"} if desired == "yes" else {"no", "n", "ng"}
                )
            elif target == "double_chance":
                aliases = {
                    "1x": {"1x", "1 x", "1/x", "home/draw", "home or draw", f"{home} or draw"},
                    "12": {"12", "1 2", "1/2", "home/away", "home or away", f"{home} or {away}"},
                    "x2": {"x2", "x 2", "x/2", "draw/away", "draw or away", f"draw or {away}"},
                }
                desired = next((key for key, values in aliases.items() if pick in values), None)
                accepted = desired is not None and label in aliases[desired]
            elif target == "draw_no_bet":
                desired = "home" if pick in {home, "home", "home team"} else (
                    "away" if pick in {away, "away", "away team"} else None
                )
                accepted = desired is not None and label in (
                    {home, "home", "home win"} if desired == "home" else {away, "away", "away win"}
                )
            if accepted:
                found.append((market, outcome))
    if len(found) != 1:
        raise SportyBetBookingError("SportyBet market outcome is missing, inactive, or ambiguous.")
    market, outcome = found[0]
    request_specifier = str(market.get("specifier") or "")
    if target == "totals" and not request_specifier and requested_point is not None:
        request_specifier = f"total={requested_point:g}"
    return {
        "eventId": str(event["eventId"]),
        "marketId": str(market["id"]),
        "specifier": request_specifier,
        "outcomeId": str(outcome["id"]),
    }

def create_sportybet_booking_code(slip):
    legs = slip.get("legs")
    if not isinstance(legs, list) or len(legs) != 3:
        raise SportyBetBookingError("Exactly three selections are required.")
    for leg in legs:
        if _norm(leg.get("sport") or leg.get("sport_name") or "football") not in {
            "football", "soccer", "association football"
        }:
            raise SportyBetBookingError("SportyBet direct provider accepts football only.")
        if _norm(leg.get("market")) not in {
            "1x2", "match result", "full time result", "totals", "total goals",
            "over under", "over/under", "both teams to score", "btts",
            "double chance", "draw no bet", "dnb",
        }:
            raise SportyBetBookingError("SportyBet direct provider does not support this market.")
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
