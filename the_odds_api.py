"""The Odds API v4 adapter.

This adapter is opt-in and read-only. It never writes credentials to the
database or logs request URLs. Returned payloads are normalized through the
platform contracts before they can be persisted.
"""
from datetime import datetime, timezone
import os

import httpx

from sports_data_contracts import validate_event_payload, validate_market_quote

BASE_URL = "https://api.the-odds-api.com/v4"


def _remaining_credits(response):
    """Return the provider quota header as an integer, or None if absent."""
    value = response.headers.get("x-requests-remaining")
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None
_MARKET_MAP = {
    "football": {"h2h": "1x2", "totals": "totals", "btts": "both_teams_to_score"},
    "basketball": {"h2h": "moneyline", "spreads": "spread", "totals": "game_totals"},
    "tennis": {"h2h": "match_winner", "spreads": "game_handicap", "totals": "total_games"},
    "baseball": {"h2h": "moneyline", "spreads": "run_line", "totals": "game_totals"},
    "ice_hockey": {"h2h": "moneyline", "spreads": "puck_line", "totals": "game_totals"},
    "american_football": {"h2h": "moneyline", "spreads": "point_spread", "totals": "game_totals"},
    "cricket": {"h2h": "match_winner", "totals": "match_totals"},
    "rugby_league": {"h2h": "match_winner", "spreads": "handicap", "totals": "match_totals"},
    "rugby_union": {"h2h": "match_winner", "spreads": "handicap", "totals": "match_totals"},
    "handball": {"h2h": "match_winner", "spreads": "handicap", "totals": "match_totals"},
    "aussie_rules": {"h2h": "match_winner", "spreads": "handicap", "totals": "match_totals"},
    "lacrosse": {"h2h": "match_winner", "spreads": "handicap", "totals": "match_totals"},
    "mma": {"h2h": "fight_winner"},
    "boxing": {"h2h": "fight_winner"},
}


class ProviderConfigurationError(RuntimeError):
    """Raised when a provider is not configured for use."""


class ProviderRequestError(RuntimeError):
    """Raised when a provider request fails or returns an invalid response."""


class TheOddsApi:
    """Minimal odds-feed client; credentials are supplied only at runtime."""

    provider_id = "the_odds_api"

    def __init__(self, api_key=None, client=None, base_url=BASE_URL):
        self._api_key = api_key or os.getenv("THE_ODDS_API_KEY")
        self._client = client
        self._base_url = base_url.rstrip("/")
        self.last_requests_remaining = None
        if not self._api_key:
            raise ProviderConfigurationError("THE_ODDS_API_KEY is not configured")

    @property
    def configured(self):
        return bool(self._api_key)

    def list_sports(self, *, all_sports=False):
        """Discover provider sport keys available to this API account.

        Returned identifiers are provider keys, not approved internal
        competition mappings. The caller must audit and map them explicitly.
        """
        params = {"apiKey": self._api_key}
        if all_sports:
            params["all"] = "true"
        url = f"{self._base_url}/sports/"
        try:
            if self._client is None:
                response = httpx.get(url, params=params, timeout=20.0)
            else:
                response = self._client.get(url, params=params, timeout=20.0)
            response.raise_for_status()
            self.last_requests_remaining = _remaining_credits(response)
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ProviderRequestError("The Odds API sport discovery failed") from exc
        if not isinstance(payload, list):
            raise ProviderRequestError("The Odds API returned an unexpected sports payload")
        required = {"key", "title", "group", "active"}
        if any(not isinstance(item, dict) or not required.issubset(item) for item in payload):
            raise ProviderRequestError("The Odds API returned malformed sport metadata")
        return [
            {
                "provider_sport_key": item["key"],
                "title": item["title"],
                "group": item["group"],
                "active": bool(item["active"]),
                "has_outrights": bool(item.get("has_outrights", False)),
                "mapping_status": "unmapped",
            }
            for item in payload
        ]

    def map_provider_markets(self, sport, provider_markets):
        """Map provider market keys to internal market IDs for one sport."""
        sport = str(sport).strip().lower()
        market_map = _MARKET_MAP.get(sport)
        if not market_map:
            raise ValueError("sport is not supported by this adapter")
        if (not isinstance(provider_markets, list) or not provider_markets
                or any(not isinstance(value, str) or not value.strip()
                       for value in provider_markets)):
            raise ValueError("provider_markets must be a non-empty list of strings")
        if len(set(provider_markets)) != len(provider_markets):
            raise ValueError("provider_markets cannot contain duplicates")
        unsupported = sorted(set(provider_markets) - set(market_map))
        if unsupported:
            raise ValueError(
                f"provider markets are not supported for {sport}: {', '.join(unsupported)}"
            )
        return sorted({market_map[value] for value in provider_markets})

    def fetch_scores(self, *, sport_key, days_from=3):
        """Fetch completed and in-window event scores for a discovered sport key."""
        sport_key = str(sport_key).strip()
        if not sport_key:
            raise ValueError("sport_key is required")
        if isinstance(days_from, bool) or not isinstance(days_from, int) or not 1 <= days_from <= 3:
            raise ValueError("days_from must be an integer between 1 and 3")
        params = {
            "apiKey": self._api_key,
            "daysFrom": days_from,
            "dateFormat": "iso",
        }
        url = f"{self._base_url}/sports/{sport_key}/scores/"
        try:
            if self._client is None:
                response = httpx.get(url, params=params, timeout=20.0)
            else:
                response = self._client.get(url, params=params, timeout=20.0)
            response.raise_for_status()
            self.last_requests_remaining = _remaining_credits(response)
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            status_code = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            detail = f" (HTTP {status_code})" if status_code is not None else ""
            raise ProviderRequestError(f"The Odds API score request failed{detail}") from exc
        if not isinstance(payload, list):
            raise ProviderRequestError("The Odds API returned an unexpected scores payload")
        return {
            "provider": self.provider_id,
            "sport_key": sport_key,
            "source_url": f"{self._base_url}/sports/{sport_key}/scores/",
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "events": payload,
            "event_count": len(payload),
            "completed_count": sum(1 for item in payload if isinstance(item, dict) and item.get("completed") is True),
            "requests_remaining": self.last_requests_remaining,
        }

    def fetch_events(self, *, sport_key, competition_id, sport):
        """Fetch fixture events without requiring odds to be available.

        The provider sport key must come from account-aware list_sports()
        discovery and the competition mapping must be reviewed explicitly.
        """
        sport = str(sport).strip().lower()
        if sport not in _MARKET_MAP:
            raise ValueError("sport is not supported by this adapter")
        params = {"apiKey": self._api_key, "dateFormat": "iso"}
        url = f"{self._base_url}/sports/{sport_key}/events/"
        try:
            if self._client is None:
                response = httpx.get(url, params=params, timeout=20.0)
            else:
                response = self._client.get(url, params=params, timeout=20.0)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            status_code = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            detail = f" (HTTP {status_code})" if status_code is not None else ""
            raise ProviderRequestError(f"The Odds API event request failed{detail}") from exc
        if not isinstance(payload, list):
            raise ProviderRequestError("The Odds API returned an unexpected events payload")

        fetched_at = datetime.now(timezone.utc).isoformat()
        events = []
        for item in payload:
            try:
                event = validate_event_payload({
                    "event_id": item["id"],
                    "competition_id": competition_id,
                    "sport": sport,
                    "start_time": item["commence_time"],
                    "home_or_player_a": item["home_team"],
                    "away_or_player_b": item["away_team"],
                    "status": "scheduled",
                    "provider": self.provider_id,
                    "source_observed_at": fetched_at,
                })
            except (KeyError, TypeError, ValueError) as exc:
                raise ProviderRequestError("Provider event failed platform validation") from exc
            events.append(event)
        return {
            "provider": self.provider_id,
            "fetched_at": fetched_at,
            "events": events,
            "event_count": len(events),
            "source_status": "provider_response_received",
            "validation_status": "structurally_valid",
        }

    def fetch_odds(self, *, sport_key, competition_id, sport, regions="us", markets=None):
        """Fetch odds and return normalized event and quote observations.

        The caller supplies an audited internal competition mapping. Provider
        sport keys are not guessed from competition names.
        """
        sport = str(sport).strip().lower()
        market_map = _MARKET_MAP.get(sport)
        if not market_map:
            raise ValueError("sport is not supported by this adapter")
        requested = list(market_map) if markets is None else markets
        if (
            not isinstance(requested, list)
            or not requested
            or any(not isinstance(item, str) or not item.strip() for item in requested)
        ):
            raise ValueError("markets must be a non-empty list of provider market keys")
        if len(set(requested)) != len(requested):
            raise ValueError("markets cannot contain duplicates")
        unsupported = sorted(set(requested) - set(market_map))
        if unsupported:
            raise ValueError(
                f"requested markets are not supported for {sport}: {', '.join(unsupported)}"
            )
        params = {
            "apiKey": self._api_key,
            "regions": regions,
            "markets": ",".join(requested),
            "oddsFormat": "decimal",
            "dateFormat": "iso",
        }
        url = f"{self._base_url}/sports/{sport_key}/odds/"
        try:
            if self._client is None:
                response = httpx.get(url, params=params, timeout=20.0)
            else:
                response = self._client.get(url, params=params, timeout=20.0)
            response.raise_for_status()
            self.last_requests_remaining = _remaining_credits(response)
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            # Do not propagate the request URL: it contains the API key.
            status_code = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            detail = f" (HTTP {status_code})" if status_code is not None else ""
            raise ProviderRequestError(f"The Odds API request failed{detail}") from exc
        if not isinstance(payload, list):
            raise ProviderRequestError("The Odds API returned an unexpected payload")

        fetched_at = datetime.now(timezone.utc).isoformat()
        events, quotes, quote_validation_errors = [], [], []
        for item in payload:
            try:
                event = validate_event_payload({
                    "event_id": item["id"],
                    "competition_id": competition_id,
                    "sport": sport,
                    "start_time": item["commence_time"],
                    "home_or_player_a": item["home_team"],
                    "away_or_player_b": item["away_team"],
                    "status": "scheduled",
                    "provider": self.provider_id,
                    "source_observed_at": fetched_at,
                })
            except (KeyError, TypeError, ValueError) as exc:
                raise ProviderRequestError("Provider event failed platform validation") from exc
            events.append(event)
            for bookmaker in item.get("bookmakers", []):
                for market in bookmaker.get("markets", []):
                    provider_market = market.get("key")
                    if provider_market not in requested:
                        continue
                    internal_market = market_map.get(provider_market)
                    if internal_market is None:
                        continue
                    captured_at = market.get("last_update") or fetched_at
                    for outcome in market.get("outcomes", []):
                        try:
                            quote = validate_market_quote({
                                "event_id": event["event_id"],
                                "competition_id": competition_id,
                                "sport": sport,
                                "market": internal_market,
                                "selection": outcome["name"],
                                "odds": outcome["price"],
                                "provider": self.provider_id,
                                "bookmaker": bookmaker.get("key"),
                                "point": outcome.get("point"),
                                "captured_at": captured_at,
                            })
                        except (KeyError, TypeError, ValueError) as exc:
                            # One malformed provider outcome must not discard
                            # every valid quote from this sport snapshot.
                            quote_validation_errors.append({
                                "market": str(market.get("key", ""))[:40],
                                "reason": str(exc)[:180],
                            })
                            continue
                        quotes.append(quote)
        return {
            "provider": self.provider_id,
            "fetched_at": fetched_at,
            "events": events,
            "quotes": quotes,
            "event_count": len(events),
            "quote_count": len(quotes),
            "rejected_quote_count": len(quote_validation_errors),
            "quote_validation_errors": quote_validation_errors[:10],
            "source_status": "provider_response_received",
            "validation_status": "structurally_valid",
        }
