"""Low-cost OddsPapi v4 credential and catalogue discovery.

This probe calls account (not quota-counted), sports, and markets only. It
intentionally does not request fixtures or odds until mappings are reviewed.
"""
import json
import os
from datetime import datetime, timezone

import httpx

BASE_URL = "https://api.oddspapi.io/v4"


def _get(client, path):
    response = client.get(f"{BASE_URL}/{path}", params={"apiKey": os.environ["ODDSPAPI_API_KEY"]})
    if response.status_code >= 400:
        # Never include request URL: it contains the API key.
        detail = None
        try:
            body = response.json()
            error = body.get("error", {}) if isinstance(body, dict) else {}
            detail = error.get("code") or error.get("message")
        except ValueError:
            pass
        raise RuntimeError(f"OddsPapi {path} request failed (HTTP {response.status_code}; {detail or 'provider error'})")
    return response.json()


def main():
    key = os.getenv("ODDSPAPI_API_KEY")
    if not key:
        report = {"provider": "oddspapi", "status": "not_configured"}
    else:
        try:
            with httpx.Client(timeout=30) as client:
                account = _get(client, "account")
                sports = _get(client, "sports")
                markets = _get(client, "markets")
            subscriptions = account.get("subscriptions", []) if isinstance(account, dict) else []
            report = {
                "provider": "oddspapi",
                "status": "authenticated",
                "checked_at": datetime.now(timezone.utc).isoformat(),
                "sports_discovered": len(sports) if isinstance(sports, list) else 0,
                "markets_discovered": len(markets) if isinstance(markets, list) else 0,
                "account_subscriptions": [
                    {
                        "is_active": item.get("is_active"),
                        "request_limit": item.get("request_limit"),
                        "request_count": item.get("request_count"),
                        "sport_ids": item.get("sport_ids", []),
                    }
                    for item in subscriptions if isinstance(item, dict)
                ],
                "sports": sports if isinstance(sports, list) else [],
                "market_types": sorted({
                    str(item.get("marketType", "")).lower()
                    for item in markets if isinstance(item, dict) and item.get("marketType")
                }) if isinstance(markets, list) else [],
                "odds_requested": False,
                "message": "Credential verified. No fixtures or odds were requested in this discovery probe.",
            }
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            report = {
                "provider": "oddspapi",
                "status": "provider_error",
                "checked_at": datetime.now(timezone.utc).isoformat(),
                "error": str(exc),
                "odds_requested": False,
            }
            with open("oddspapi_discovery.json", "w", encoding="utf-8") as handle:
                json.dump(report, handle, indent=2, sort_keys=True)
            raise SystemExit(f"OddsPapi discovery failed: {exc}")
    with open("oddspapi_discovery.json", "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
    print(f"OddsPapi discovery status: {report['status']}")
    print(f"Sports discovered: {report.get('sports_discovered', 0)}")
    print(f"Markets discovered: {report.get('markets_discovered', 0)}")
    print("Odds requests made: no")


if __name__ == "__main__":
    main()
