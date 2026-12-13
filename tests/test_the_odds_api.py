import httpx
import pytest

from the_odds_api import (
    ProviderConfigurationError,
    ProviderRequestError,
    TheOddsApi,
)


def _response():
    return [{
        "id": "event-123",
        "commence_time": "2026-12-09T19:00:00Z",
        "home_team": "Boston",
        "away_team": "New York",
        "bookmakers": [{
            "key": "book-a",
            "markets": [
                {"key": "h2h", "last_update": "2026-12-08T18:00:00Z",
                 "outcomes": [{"name": "Boston", "price": 1.8},
                              {"name": "New York", "price": 2.1}]},
                {"key": "spreads", "last_update": "2026-12-08T18:00:00Z",
                 "outcomes": [{"name": "Boston", "price": 1.9, "point": -3.5}]},
            ],
        }],
    }]


def test_requires_api_key():
    with pytest.raises(ProviderConfigurationError, match="not configured"):
        TheOddsApi(api_key="")


def test_fetch_normalizes_events_and_quotes_without_exposing_key():
    def handler(request):
        assert request.url.params["apiKey"] == "secret-test-key"
        return httpx.Response(200, json=_response())

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = TheOddsApi(api_key="secret-test-key", client=client)
    result = adapter.fetch_odds(
        sport_key="basketball_nba",
        competition_id="nba",
        sport="basketball",
        markets=["h2h", "spreads"],
    )
    assert result["event_count"] == 1
    assert result["quote_count"] == 3
    assert result["events"][0]["provider"] == "the_odds_api"
    assert {q["market"] for q in result["quotes"]} == {"moneyline", "spread"}
    assert result["quotes"][2]["point"] == -3.5
    client.close()


def test_rejects_cross_sport_market_before_request():
    adapter = TheOddsApi(api_key="secret")
    with pytest.raises(ValueError, match="not supported"):
        adapter.fetch_odds(
            sport_key="basketball_nba",
            competition_id="nba",
            sport="basketball",
            markets=["both_teams_to_score"],
        )


def test_provider_error_does_not_leak_api_key():
    def handler(request):
        return httpx.Response(503, text="temporarily unavailable")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = TheOddsApi(api_key="secret-test-key", client=client)
    with pytest.raises(ProviderRequestError) as error:
        adapter.fetch_odds(
            sport_key="basketball_nba",
            competition_id="nba",
            sport="basketball",
        )
    assert "secret-test-key" not in str(error.value)
    client.close()


def test_rejects_non_list_provider_payload():
    def handler(request):
        return httpx.Response(200, json={"error": "bad response"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = TheOddsApi(api_key="secret", client=client)
    with pytest.raises(ProviderRequestError, match="unexpected payload"):
        adapter.fetch_odds(
            sport_key="basketball_nba",
            competition_id="nba",
            sport="basketball",
        )
    client.close()



@pytest.mark.parametrize("sport,markets,expected", [
    ("cricket", ["h2h", "totals"], {"match_winner", "match_totals"}),
    ("rugby_union", ["h2h", "spreads", "totals"], {"match_winner", "handicap", "match_totals"}),
    ("handball", ["h2h"], {"match_winner"}),
    ("mma", ["h2h"], {"fight_winner"}),
    ("boxing", ["h2h"], {"fight_winner"}),
])
def test_additional_sport_market_mappings(sport, markets, expected):
    adapter = TheOddsApi(api_key="secret")
    assert set(adapter.map_provider_markets(sport, markets)) == expected


@pytest.mark.parametrize("markets", [[], "", ["h2h", ""], [None]])
def test_rejects_empty_or_malformed_explicit_market_requests(markets):
    adapter = TheOddsApi(api_key="secret")
    with pytest.raises(ValueError, match="markets must be a non-empty list"):
        adapter.fetch_odds(
            sport_key="basketball_nba",
            competition_id="nba",
            sport="basketball",
            markets=markets,
        )


def test_rejects_duplicate_explicit_market_requests():
    adapter = TheOddsApi(api_key="secret")
    with pytest.raises(ValueError, match="cannot contain duplicates"):
        adapter.fetch_odds(
            sport_key="basketball_nba",
            competition_id="nba",
            sport="basketball",
            markets=["h2h", "h2h"],
        )


def test_none_market_request_uses_supported_defaults():
    adapter = TheOddsApi(api_key="secret")
    assert adapter.map_provider_markets("basketball", ["h2h", "spreads", "totals"]) == [
        "game_totals", "moneyline", "spread"
    ]

@pytest.mark.parametrize("sport,expected", [
    ("basketball", "moneyline"),
    ("american_football", "moneyline"),
    ("aussie_rules", "match_winner"),
    ("boxing", "fight_winner"),
    ("cricket", "match_winner"),
    ("handball", "match_winner"),
    ("ice_hockey", "moneyline"),
    ("mma", "fight_winner"),
    ("rugby_league", "match_winner"),
    ("rugby_union", "match_winner"),
])
def test_provider_winner_market_is_mapped_for_each_additional_sport(sport, expected):
    adapter = TheOddsApi(api_key="secret")
    assert adapter.map_provider_markets(sport, ["h2h"]) == [expected]

def test_invalid_provider_outcome_does_not_discard_valid_market_quotes():
    def handler(request):
        payload = _response()
        payload[0]["bookmakers"][0]["markets"][0]["outcomes"][0]["price"] = 1.0
        return httpx.Response(200, json=payload)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = TheOddsApi(api_key="secret-test-key", client=client)
    result = adapter.fetch_odds(
        sport_key="basketball_nba",
        competition_id="nba",
        sport="basketball",
        markets=["h2h"],
    )
    assert result["quote_count"] == 1
    assert result["rejected_quote_count"] == 1
    assert result["quotes"][0]["selection"] == "New York"
    client.close()



def test_maps_soccer_btts_market():
    adapter = TheOddsApi(api_key="secret")
    assert adapter.map_provider_markets("football", ["h2h", "totals", "btts"]) == [
        "1x2", "both_teams_to_score", "totals"
    ]


def test_sport_discovery_records_remaining_quota_without_spending_credits():
    def handler(request):
        return httpx.Response(200, headers={"x-requests-remaining": "0"}, json=[{
            "key": "basketball_nba", "title": "NBA", "group": "Basketball", "active": True,
        }])

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = TheOddsApi(api_key="secret", client=client)
    assert adapter.list_sports()[0]["provider_sport_key"] == "basketball_nba"
    assert adapter.last_requests_remaining == 0
    client.close()


def test_odds_fetch_updates_remaining_quota_header():
    def handler(request):
        return httpx.Response(200, headers={"x-requests-remaining": "17"}, json=_response())

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = TheOddsApi(api_key="secret", client=client)
    adapter.fetch_odds(sport_key="basketball_nba", competition_id="nba", sport="basketball", markets=["h2h"])
    assert adapter.last_requests_remaining == 17
    client.close()


def test_fetch_scores_returns_completed_provider_events():
    payload = [{
        "id": "event-123",
        "commence_time": "2026-12-09T19:00:00Z",
        "home_team": "Boston",
        "away_team": "New York",
        "completed": True,
        "scores": [{"name": "Boston", "score": "3"}, {"name": "New York", "score": "1"}],
    }]

    def handler(request):
        assert request.url.path.endswith("/sports/basketball_nba/scores/")
        assert request.url.params["daysFrom"] == "3"
        return httpx.Response(200, json=payload, headers={"x-requests-remaining": "88"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = TheOddsApi(api_key="secret-test-key", client=client)
    result = adapter.fetch_scores(sport_key="basketball_nba", days_from=3)
    assert result["completed_count"] == 1
    assert result["source_url"] == "https://api.the-odds-api.com/v4/sports/basketball_nba/scores/"
    assert result["events"][0]["scores"][0]["score"] == "3"
    assert result["requests_remaining"] == 88
    client.close()


def test_fetch_scores_rejects_invalid_days_from():
    adapter = TheOddsApi(api_key="secret")
    with pytest.raises(ValueError, match="days_from"):
        adapter.fetch_scores(sport_key="basketball_nba", days_from=4)


def test_fetch_scores_provider_error_does_not_leak_key():
    def handler(request):
        return httpx.Response(503, text="temporarily unavailable")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = TheOddsApi(api_key="secret-test-key", client=client)
    with pytest.raises(ProviderRequestError) as error:
        adapter.fetch_scores(sport_key="basketball_nba")
    assert "secret-test-key" not in str(error.value)
    client.close()
