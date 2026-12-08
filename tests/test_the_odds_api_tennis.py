import httpx

from the_odds_api import TheOddsApi


def test_tennis_h2h_and_total_markets_map_to_tennis_catalogue():
    payload = [{
        "id": "tennis-1",
        "commence_time": "2026-12-09T19:00:00Z",
        "home_team": "Player A",
        "away_team": "Player B",
        "bookmakers": [{
            "key": "book-a",
            "markets": [{
                "key": "h2h",
                "last_update": "2026-12-08T18:00:00Z",
                "outcomes": [{"name": "Player A", "price": 1.7}],
            }, {
                "key": "totals",
                "last_update": "2026-12-08T18:00:00Z",
                "outcomes": [{"name": "Over", "price": 1.9, "point": 22.5}],
            }],
        }],
    }]

    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json=payload)
    ))
    adapter = TheOddsApi(api_key="secret", client=client)
    result = adapter.fetch_odds(
        sport_key="tennis_atp",
        competition_id="atp_tour",
        sport="tennis",
        markets=["h2h", "totals"],
    )
    assert {quote["market"] for quote in result["quotes"]} == {
        "match_winner", "total_games"
    }
    client.close()
