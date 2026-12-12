"""Independent MyBetCode fallback for verified three-leg football/basketball codes."""
import json
import os
import urllib.error
import urllib.parse
import urllib.request

API_BASE = os.getenv("MYBETCODE_API_BASE", "https://api.mybetcode.com/api/v1").rstrip("/")
DEFAULT_BOOKMAKERS = ("sportybet:ke", "bangbet", "nairabet")


class MyBetCodeError(RuntimeError):
    pass


def _request(path, api_key, payload=None, params=None, timeout=25):
    headers = {"Accept": "application/json", "X-API-Key": api_key}
    body = None
    url = API_BASE + path
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, data=body, headers=headers,
                                     method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:400]
        raise MyBetCodeError(f"MyBetCode rejected {path} (HTTP {error.code}): {detail}") from None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        raise MyBetCodeError(f"MyBetCode request failed: {error}") from None
    if not isinstance(result, dict) or result.get("message") != "success":
        reason = result.get("error", "invalid response") if isinstance(result, dict) else "invalid response"
        raise MyBetCodeError(f"MyBetCode {path} failed: {reason}")
    data = result.get("data")
    if not isinstance(data, dict):
        raise MyBetCodeError(f"MyBetCode {path} returned no data object.")
    return data


def _norm(value):
    return " ".join(str(value or "").casefold().replace("-", " ").split())


def _selection(leg):
    sport = _norm(leg.get("sport_name") or leg.get("sport") or "football")
    if sport in {"football", "soccer", "association football"}:
        sport_id = "soccer"
    elif sport == "basketball":
        sport_id = "basketball"
    else:
        raise MyBetCodeError("MyBetCode fallback currently supports football and basketball legs only.")

    market, pick = _norm(leg.get("market")), _norm(leg.get("selection"))
    home, away = _norm(leg.get("participant_a")), _norm(leg.get("participant_b"))
    specifier = None

    if sport_id == "basketball":
        if market in {"moneyline", "match winner", "match_winner", "winner"}:
            market_key = "_1x2"
            pick_key = (
                "home" if pick in {home, "home", "1", "player a", "side a"}
                else "away" if pick in {away, "away", "2", "player b", "side b"}
                else None
            )
        elif market in {"totals", "total", "game totals", "game_totals", "match totals", "match_totals", "over under", "over_under"}:
            market_key = "over_under"
            pick_key = "over" if pick in {"over", "o"} else "under" if pick in {"under", "u"} else None
            specifier = leg.get("point")
        else:
            raise MyBetCodeError(
                f"MyBetCode basketball fallback does not support market '{leg.get('market')}'."
            )
    elif market in {"1x2", "match result", "full time result"}:
        market_key = "_1x2"
        pick_key = "home" if pick in {home, "home", "1"} else "away" if pick in {away, "away", "2"} else "draw" if pick in {"draw", "tie", "x"} else None
    elif market == "double chance":
        market_key, pick_key = "double_chance", {"1x": "1x", "x2": "x2", "12": "12"}.get(pick)
    elif market in {"draw no bet", "draw_no_bet"}:
        market_key = "draw_no_bet"
        pick_key = "home" if pick in {home, "home", "1"} else "away" if pick in {away, "away", "2"} else None
    elif market in {"totals", "total", "over under", "over_under"}:
        market_key = "over_under"
        pick_key = "over" if pick in {"over", "o"} else "under" if pick in {"under", "u"} else None
        specifier = leg.get("point")
    elif market in {"both teams to score", "both_teams_to_score", "btts"}:
        market_key = "gg_ng"
        pick_key = "yes" if pick in {"yes", "y"} else "no" if pick in {"no", "n"} else None
    else:
        raise MyBetCodeError(f"MyBetCode does not support market '{leg.get('market')}'.")
    if not pick_key:
        raise MyBetCodeError(f"MyBetCode cannot map selection '{leg.get('selection')}'.")
    if market_key == "over_under" and specifier is None:
        raise MyBetCodeError("MyBetCode totals selection is missing its line.")
    item = {
        "sport_id": sport_id, "home_team": leg["participant_a"],
        "away_team": leg["participant_b"], "kickoff_utc": leg["kickoff"],
        "competition": leg.get("competition", ""), "market": market_key,
        "pick": pick_key, "odds": float(leg["odds"]),
    }
    if specifier is not None:
        item["specifier"] = str(specifier)
    return item

def create_mybetcode_booking_code(slip, api_key, bookmakers=None):
    """Try configured destinations in order; load the code back and verify all 3 legs."""
    if not api_key or not str(api_key).strip():
        raise MyBetCodeError("MYBETCODE_API_KEY is not configured.")
    legs = slip.get("legs")
    if not isinstance(legs, list) or len(legs) != 3:
        raise MyBetCodeError("MyBetCode requires exactly three slip legs.")
    selections = [_selection(leg) for leg in legs]
    configured = bookmakers or tuple(
        item.strip() for item in os.getenv("MYBETCODE_BOOKMAKERS", ",".join(DEFAULT_BOOKMAKERS)).split(",")
        if item.strip()
    )
    failures = []
    for bookmaker in configured:
        try:
            generated = _request("/generate", api_key, {
                "bookie": bookmaker, "selections": selections, "skip_unresolved": False,
            })
            code = generated.get("share_code") or generated.get("code")
            if not code:
                raise MyBetCodeError("MyBetCode did not return a booking code.")
            checked = _request("/lookup", api_key, params={"bookie": bookmaker, "code": str(code)})
            if checked.get("valid") is not True or int(checked.get("selection_count") or 0) != 3:
                raise MyBetCodeError("Code failed validity or exact-three-selection verification.")
            return {
                "provider": "MyBetCode", "bookmaker": str(bookmaker), "code": str(code),
                "verified": True, "total_odds": checked.get("total_odds") or generated.get("total_odds"),
                "selection_count": 3,
            }
        except (MyBetCodeError, TypeError, ValueError, KeyError) as error:
            message = str(error)
            failures.append(f"{bookmaker}: {message[:250]}")
            # A timeout/5xx/invalid response after /generate may mean a code
            # was created but not returned. Never try another bookmaker then.
            if any(marker in message.casefold() for marker in (
                "http 401", "http 403", "http 429", "http 5",
                "rate limit exceeded",
                "code failed validity or exact-three-selection verification.",
                "request failed", "did not return a booking code",
                "returned no data object", "invalid response",
            )):
                break
    raise MyBetCodeError("No MyBetCode destination produced a verified code. " + " | ".join(failures))
