"""Read-only API-Sports football fixtures adapter."""
from datetime import datetime, timezone
import os

import httpx

from sports_data_contracts import validate_event_payload

BASE_URL = "https://v3.football.api-sports.io"


class ApiSportsConfigurationError(RuntimeError):
    pass


class ApiSportsRequestError(RuntimeError):
    pass


class ApiSportsFootball:
    provider_id = "api_sports_football"

    def __init__(self, api_key=None, client=None, base_url=BASE_URL):
        self._api_key = api_key or os.getenv("API_SPORTS_KEY")
        self._client = client
        self._base_url = base_url.rstrip("/")
        if not self._api_key:
            raise ApiSportsConfigurationError("API_SPORTS_KEY is not configured")

    def discover_current_leagues(self):
        """Discover current football leagues and seasons available to this account.

        This is provider metadata only: it does not approve an internal mapping.
        """
        url = f"{self._base_url}/leagues"
        try:
            if self._client is None:
                response = httpx.get(
                    url, params={"current": "true"},
                    headers={"x-apisports-key": self._api_key}, timeout=25.0,
                )
            else:
                response = self._client.get(
                    url, params={"current": "true"},
                    headers={"x-apisports-key": self._api_key}, timeout=25.0,
                )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            status_code = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            detail = f" (HTTP {status_code})" if status_code is not None else f" ({type(exc).__name__})"
            raise ApiSportsRequestError(f"API-Sports league discovery failed{detail}") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("response"), list):
            raise ApiSportsRequestError("API-Sports returned an unexpected leagues payload")
        if payload.get("errors"):
            # Provider error bodies are useful for distinguishing an account/plan
            # restriction from a transient outage. Keep the excerpt bounded and
            # never include request headers or credentials.
            details = str(payload.get("errors"))[:400]
            raise ApiSportsRequestError(f"API-Sports returned league errors: {details}")
        leagues = []
        for row in payload["response"]:
            try:
                league = row["league"]
                country = row.get("country") or {}
                seasons = row.get("seasons") or []
                leagues.append({
                    "league_id": int(league["id"]),
                    "name": str(league["name"]),
                    "type": str(league.get("type") or "unknown"),
                    "country": str(country.get("name") or "International"),
                    "current_seasons": sorted({
                        int(season["year"]) for season in seasons
                        if season.get("current") is True and season.get("year") is not None
                    }),
                })
            except (KeyError, TypeError, ValueError) as exc:
                raise ApiSportsRequestError(
                    "API-Sports league metadata was malformed"
                ) from exc
        return {
            "provider": self.provider_id,
            "leagues": leagues,
            "league_count": len(leagues),
            "requests_remaining": response.headers.get("x-ratelimit-requests-remaining"),
            "source_status": "provider_response_received",
        }

    def fetch_fixtures(self, *, competition_id, league_id, season, internal_sport="football", window="next", window_count=20):
        """Fetch a bounded set of recent or upcoming league fixtures."""
        if internal_sport != "football":
            raise ValueError("this API-Sports adapter currently supports football only")
        try:
            league_id = int(league_id)
            season = int(season)
        except (TypeError, ValueError) as exc:
            raise ValueError("league_id and season must be integers") from exc
        if league_id <= 0 or season < 2000 or season > 2100:
            raise ValueError("league_id or season is outside the accepted range")
        window = str(window).strip().lower()
        if window not in {"next", "last", "season"}:
            raise ValueError("window must be next, last, or season")
        try:
            window_count = int(window_count)
        except (TypeError, ValueError) as exc:
            raise ValueError("window_count must be an integer") from exc
        if window != "season" and (window_count < 1 or window_count > 20):
            raise ValueError("window_count must be between 1 and 20")
        params = {"league": league_id, "season": season}
        if window in {"next", "last"}:
            params[window] = window_count
        url = f"{self._base_url}/fixtures"
        try:
            if self._client is None:
                response = httpx.get(
                    url, params=params,
                    headers={"x-apisports-key": self._api_key}, timeout=25.0,
                )
            else:
                response = self._client.get(
                    url, params=params,
                    headers={"x-apisports-key": self._api_key}, timeout=25.0,
                )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            status_code = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            detail = f" (HTTP {status_code})" if status_code is not None else f" ({type(exc).__name__})"
            raise ApiSportsRequestError(f"API-Sports fixture request failed{detail}") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("response"), list):
            raise ApiSportsRequestError("API-Sports returned an unexpected fixtures payload")
        if payload.get("errors"):
            details = str(payload.get("errors"))[:400]
            raise ApiSportsRequestError(f"API-Sports returned fixture errors: {details}")
        observed_at = datetime.now(timezone.utc).isoformat()
        events = []
        for row in payload["response"]:
            try:
                fixture = row["fixture"]
                teams = row["teams"]
                status_short = fixture["status"]["short"]
                status = "finished" if status_short in {"FT", "AET", "PEN"} else (
                    "live" if status_short not in {"NS", "TBD", "PST", "CANC", "ABD"} else
                    "postponed" if status_short == "PST" else
                    "cancelled" if status_short in {"CANC", "ABD"} else "scheduled"
                )
                events.append(validate_event_payload({
                    "event_id": str(fixture["id"]),
                    "competition_id": competition_id,
                    "sport": "football",
                    "start_time": fixture["date"],
                    "home_or_player_a": teams["home"]["name"],
                    "away_or_player_b": teams["away"]["name"],
                    "status": status,
                    "provider": self.provider_id,
                    "source_observed_at": observed_at,
                }))
            except (KeyError, TypeError, ValueError) as exc:
                raise ApiSportsRequestError("API-Sports fixture failed platform validation") from exc
        return {
            "provider": self.provider_id,
            "fetched_at": observed_at,
            "events": events,
            "event_count": len(events),
            "source_status": "provider_response_received",
            "validation_status": "structurally_valid",
            "requests_remaining": response.headers.get("x-ratelimit-requests-remaining"),
        }
