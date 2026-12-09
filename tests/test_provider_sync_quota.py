from provider_sync import sync_mappings


class QuotaExhaustedAdapter:
    provider_id = "the_odds_api"
    last_requests_remaining = 0
    calls = 0

    def map_provider_markets(self, sport, provider_markets):
        return ["moneyline"]

    def fetch_odds(self, **kwargs):
        self.calls += 1
        raise AssertionError("must not call odds endpoint after quota reaches zero")


def test_sync_skips_all_mappings_when_discovery_reports_zero_credits():
    adapter = QuotaExhaustedAdapter()
    mappings = [{
        "competition_id": "nba",
        "sport": "basketball",
        "provider_sport_key": "basketball_nba",
        "markets": ["moneyline"],
        "provider_markets": ["h2h"],
    }]
    result = sync_mappings(
        adapter, connection=None, mappings=mappings,
        discovered_sports=[{
            "provider_sport_key": "basketball_nba",
            "active": True,
        }],
    )
    assert result[0]["status"] == "skipped_quota_exhausted"
    assert adapter.calls == 0
