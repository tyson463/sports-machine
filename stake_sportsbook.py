"""Read-only Stake Sportsbook API adapter.

This adapter discovers sports, tournaments and fixtures only. Stake's public
Sportsbook API does not document betslip creation or booking-code minting.
Never use account/session tokens here; only SPORTSBOOK_API_KEY is accepted.
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request

BASE_URL = "https://sportsbook-api.stake.com"
LANGUAGE = os.getenv("STAKE_SPORTSBOOK_LANGUAGE", "en")
TIMEOUT = 20


class StakeSportsbookError(RuntimeError):
    pass


def _get(path, params=None, api_key=None):
    url = BASE_URL + "/" + LANGUAGE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    headers = {"Accept": "application/json"}
    key = (api_key or os.getenv("SPORTSBOOK_API_KEY", "")).strip()
    if key:
        headers["X-API-Key"] = key
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise StakeSportsbookError("Stake Sportsbook API HTTP %s: %s" % (exc.code, detail)) from None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise StakeSportsbookError("Stake Sportsbook API request failed: %s" % type(exc).__name__) from None
    if not isinstance(data, dict) or "data" not in data:
        raise StakeSportsbookError("Stake Sportsbook API returned an invalid response.")
    return data


def list_sports(limit=30, offset=0, api_key=None):
    return _get("/sports", {"limit": limit, "offset": offset}, api_key)


def list_tournaments(sport_id, limit=30, offset=0, api_key=None):
    if not str(sport_id or "").strip():
        raise StakeSportsbookError("sport_id is required.")
    return _get("/sports/%s/tournaments" % urllib.parse.quote(str(sport_id), safe=""),
                {"limit": limit, "offset": offset}, api_key)


def list_matches(sport_id, tournament_id, limit=30, offset=0, api_key=None):
    if not str(sport_id or "").strip() or not str(tournament_id or "").strip():
        raise StakeSportsbookError("sport_id and tournament_id are required.")
    return _get("/sports/%s/tournaments/%s/matches" % (
        urllib.parse.quote(str(sport_id), safe=""),
        urllib.parse.quote(str(tournament_id), safe="")),
        {"limit": limit, "offset": offset}, api_key)


def health_check(api_key=None):
    payload = list_sports(limit=1, offset=0, api_key=api_key)
    return {"ok": True, "provider": "Stake Sportsbook", "read_only": True,
            "api_key_configured": bool((api_key or os.getenv("SPORTSBOOK_API_KEY", "")).strip()),
            "sports_returned": len(payload.get("data") or [])}
