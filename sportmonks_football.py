"""Read-only Sportmonks Football API v3 client for free-plan discovery.

This module deliberately does not persist provider data or create scoring CSVs.
A provider response is not, by itself, proof of commercial/model-training rights.
"""
import os

import httpx

BASE_URL = "https://api.sportmonks.com/v3/football"
FREE_PLAN_LEAGUES = {
    271: "Danish Superliga",
    501: "Scottish Premiership",
}


class SportmonksConfigurationError(RuntimeError):
    """Raised when the provider token is unavailable."""


class SportmonksRequestError(RuntimeError):
    """Raised when the provider request fails or is malformed."""


class SportmonksFootball:
    provider_id = "sportmonks_football"

    def __init__(self, api_token=None, client=None, base_url=BASE_URL):
        self._api_token = api_token or os.getenv("SPORTMONKS_API_TOKEN")
        self._client = client
        self._base_url = base_url.rstrip("/")
        if not self._api_token:
            raise SportmonksConfigurationError(
                "SPORTMONKS_API_TOKEN is not configured"
            )

    def _get(self, path, params=None):
        query = dict(params or {})
        query["api_token"] = self._api_token
        url = f"{self._base_url}/{path.lstrip('/')}"
        try:
            if self._client is None:
                response = httpx.get(url, params=query, timeout=25.0)
            else:
                response = self._client.get(url, params=query, timeout=25.0)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            status = (
                exc.response.status_code
                if isinstance(exc, httpx.HTTPStatusError)
                else None
            )
            detail = f" (HTTP {status})" if status is not None else ""
            # Never expose the request URL: it contains the API token.
            raise SportmonksRequestError(
                f"Sportmonks request failed{detail}"
            ) from exc
        if not isinstance(payload, dict) or "data" not in payload:
            raise SportmonksRequestError(
                "Sportmonks returned an unexpected response shape"
            )
        return payload

    def inspect_free_plan_leagues(self):
        """Read league metadata and available seasons for the published free leagues."""
        results = []
        for league_id, expected_name in FREE_PLAN_LEAGUES.items():
            payload = self._get(
                f"leagues/{league_id}",
                {"include": "seasons"},
            )
            league = payload["data"]
            if not isinstance(league, dict):
                raise SportmonksRequestError(
                    f"League {league_id} returned an unexpected data shape"
                )
            seasons = league.get("seasons") or []
            if not isinstance(seasons, list):
                raise SportmonksRequestError(
                    f"League {league_id} returned malformed seasons"
                )
            normalized_seasons = []
            for season in seasons:
                if not isinstance(season, dict) or season.get("id") is None:
                    continue
                normalized_seasons.append({
                    "season_id": season["id"],
                    "name": season.get("name"),
                    "starting_at": season.get("starting_at"),
                    "ending_at": season.get("ending_at"),
                })
            results.append({
                "league_id": league_id,
                "expected_free_plan_league": expected_name,
                "provider_name": league.get("name"),
                "access_status": "returned_by_account",
                "seasons_returned": len(normalized_seasons),
                "seasons": normalized_seasons,
            })
        return {
            "provider": self.provider_id,
            "api_version": "v3",
            "status": "discovery_succeeded",
            "data_persisted": False,
            "scoring_data_created": False,
            "leagues": results,
        }
