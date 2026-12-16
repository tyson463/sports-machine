import json
from datetime import datetime, timezone

import oddspapi_sync as sync_module


def test_maps_only_known_competitions_and_disambiguates_serie_a():
    assert sync_module.map_competition("football", "LaLiga", "Spain") == "esp_la_liga"
    assert sync_module.map_competition("football", "Serie A", "Italy") == "ita_serie_a"
    assert sync_module.map_competition("football", "Serie A", "Brazil") == "bra_serie_a"
    assert sync_module.map_competition("football", "Unknown Cup", "Nowhere") is None
    assert sync_module.map_competition("football", "Premier League", "Lebanon") is None
    assert sync_module.map_competition("football", "Premier League", "England") == "eng_premier_league"
    assert sync_module.map_competition("basketball", "NBA", "USA") == "nba"
    assert sync_module.map_competition("football", "UEFA Europa League", "International Clubs") == "uefa_europa_league"


def test_market_mapping_covers_winner_totals_and_btts():
    assert sync_module._market_name("football", "1x2") == "1x2"
    assert sync_module._market_name("football", "bothteamsscore") == "both_teams_to_score"
    assert sync_module._market_name("football", "doublechance") == "double_chance"
    assert sync_module._market_name("football", "drawnobet") == "draw_no_bet"
    assert sync_module._market_name("football", "totals") == "totals"
    assert sync_module._market_name("football", "totals-corners") == "corners"
    assert sync_module._market_name("basketball", "moneyline") == "moneyline"
    assert sync_module._market_name("basketball", "totals-points", "quarter") == "quarter_totals"
    assert sync_module._market_name("tennis", "totals-games") == "total_games"
    assert sync_module._market_name("boxing", "moneyline") == "fight_winner"
    assert sync_module._market_name("football", "spreads") == "asian_handicap"
    assert sync_module._market_name("basketball", "spreads-points") == "spread"
    assert sync_module._market_name("baseball", "runline") == "run_line"
    assert sync_module._market_name("ice_hockey", "puckline") == "puck_line"
    assert sync_module._market_name("american_football", "pointspread") == "point_spread"
    assert sync_module._market_name("tennis", "gamehandicap") == "game_handicap"
    assert sync_module._market_name("football", "player_props") is None
    assert sync_module._selection("Boston Celtics -3.5", "spread", "Boston Celtics", "New York Knicks") == "Boston Celtics"
    assert sync_module._selection("Away +3.5", "spread", "Boston Celtics", "New York Knicks") == "New York Knicks"
    assert sync_module._selection("1X", "double_chance", "Boston", "New York") == "1X"
    assert sync_module._selection("Home", "draw_no_bet", "Boston", "New York") == "Boston"


def test_extract_quotes_reads_active_bookmaker_prices_and_deduplicates_clones():
    fixture = {
        "fixtureId": "fixture-1",
        "sportId": 10,
        "participant1Name": "Arsenal",
        "participant2Name": "Chelsea",
        "updatedAt": "2026-12-09T10:00:00Z",
        "bookmakerOdds": {},
    }
    market = {
        "101": {
            "sportId": 10,
            "marketType": "1x2",
            "period": "fulltime",
            "handicap": 0,
            "outcomes": [
                {"outcomeId": 1, "outcomeName": "1"},
                {"outcomeId": 2, "outcomeName": "X"},
                {"outcomeId": 3, "outcomeName": "2"},
            ],
        }
    }
    for slug in ("book_a", "book_b", "book_c"):
        fixture["bookmakerOdds"][slug] = {
            "bookmakerIsActive": True,
            "suspended": False,
            "markets": {
                "101": {
                    "marketActive": True,
                    "outcomes": {
                        str(outcome): {"players": {"0": {
                            "active": True, "price": price,
                            "changedAt": "2026-12-09T10:00:00Z",
                        }}}
                        for outcome, price in ((1, 2.0), (2, 3.2), (3, 4.0))
                    },
                }
            },
        }
    quotes = sync_module._extract_quotes(fixture, market, "eng_premier_league", "football")
    # The exact same full price vector is conservatively counted once.
    assert len(quotes) == 3
    assert {row["selection"] for row in quotes} == {"Arsenal", "Draw", "Chelsea"}
    assert {row["provider"] for row in quotes} == {"oddspapi"}
    assert all(row["event_id"] == "oddspapi:fixture-1" for row in quotes)


class FakeResponse:
    def __init__(self, payload):
        self.status_code = 200
        self._payload = payload

    def json(self):
        return self._payload


class FakeClient:
    def __init__(self, payloads):
        self.payloads = payloads
        self.calls = []

    def get(self, url, params):
        path = url.rsplit("/", 1)[-1]
        self.calls.append((path, params))
        return FakeResponse(self.payloads[path])


def test_quota_guard_stops_before_market_or_fixture_requests(monkeypatch, tmp_path):
    monkeypatch.setenv("ODDSPAPI_API_KEY", "test-only")
    monkeypatch.setenv("ODDSPAPI_SECONDARY_SPORT", "basketball")
    monkeypatch.setenv("SPORTS_MARKET_DB", str(tmp_path / "sports.sqlite3"))
    client = FakeClient({
        "account": {"subscriptions": [{
            "is_active": True, "request_limit": 250, "request_count": 249,
        }]}
    })
    result = sync_module.sync(
        now=datetime(2026, 12, 9, tzinfo=timezone.utc),
        client=client,
    )
    assert result["status"] == "skipped_quota_guard"
    assert [call[0] for call in client.calls] == ["account"]
    assert result["requests_made"] == 1
    assert result["request_limit"] == 250
    assert result["request_count"] == 249
    assert result["requests_remaining_before_sync"] == 0
    assert result["quota_guard_required_requests"] == 5
    assert result["quota_guard_available_requests"] == 0
    assert result["sport_diagnostics"]["football"]["status"] == "not_attempted_quota_guard"
    assert result["sport_diagnostics"]["basketball"]["status"] == "not_attempted_quota_guard"


def test_quota_guard_preserves_remaining_credits_before_catalogue_request(monkeypatch, tmp_path):
    monkeypatch.setenv("ODDSPAPI_API_KEY", "test-only")
    monkeypatch.setenv("SPORTS_MARKET_DB", str(tmp_path / "sports.sqlite3"))
    client = FakeClient({
        "account": {"subscriptions": [{
            "is_active": True, "request_limit": 250, "request_count": 245,
        }]}
    })
    result = sync_module.sync(
        now=datetime(2026, 12, 9, 6, 17, tzinfo=timezone.utc),
        request_budget=6,
        sports_per_run=2,
        max_odds_requests=1,
        fixtures_per_sport=1,
        client=client,
    )
    assert result["status"] == "skipped_quota_guard"
    assert [call[0] for call in client.calls] == ["account"]
    assert result["requests_made"] == 1


def test_rotation_keeps_football_first_and_rotates_secondary_sport():
    selected = sync_module._selected_sports(datetime(2026, 12, 9, 6, 17, tzinfo=timezone.utc), limit=2)
    assert len(selected) == 2
    assert selected[0][1] == "football"
    assert selected[1][1] != "football"


def test_fixture_not_found_is_treated_as_an_empty_window():
    class NotFound:
        status_code = 404

        @staticmethod
        def json():
            return {"error": {"code": "FIXTURE_NOT_FOUND"}}

    class Client:
        @staticmethod
        def get(url, params):
            return NotFound()

    assert sync_module._get(Client(), "fixtures", {"sportId": 38}, "test-only") == []



def test_rotation_changes_secondary_sport_daily_and_is_stable_within_day():
    morning = datetime(2026, 12, 9, 6, 17, tzinfo=timezone.utc)
    afternoon = datetime(2026, 12, 9, 14, 17, tzinfo=timezone.utc)
    next_day = datetime(2026, 12, 10, 6, 17, tzinfo=timezone.utc)

    morning_set = sync_module._selected_sports(morning, limit=2)
    afternoon_set = sync_module._selected_sports(afternoon, limit=2)
    next_day_set = sync_module._selected_sports(next_day, limit=2)

    assert morning_set == afternoon_set
    assert morning_set[0][1] == next_day_set[0][1] == "football"
    assert morning_set[1] != next_day_set[1]


def test_core_secondary_sports_all_get_a_refresh_within_three_days():
    start = datetime(2026, 12, 9, 6, 17, tzinfo=timezone.utc)
    selected = {
        sync_module._selected_sports(
            start.replace(day=start.day + offset), limit=2
        )[1][1]
        for offset in range(3)
    }
    assert selected == {"basketball", "tennis", "ice_hockey"}


def test_fixture_window_selects_next_non_overlapping_batch():
    fixtures = list(range(8))
    assert sync_module._fixture_window(fixtures, offset=0, limit=3) == [0, 1, 2]
    assert sync_module._fixture_window(fixtures, offset=3, limit=3) == [3, 4, 5]
    assert sync_module._fixture_window(fixtures, offset=20, limit=3) == []
    assert sync_module._fixture_window(fixtures, offset=-2, limit=2) == [0, 1]



def test_secondary_sport_override_pins_basketball_or_tennis_without_changing_football():
    now = datetime(2026, 12, 9, tzinfo=timezone.utc)
    assert sync_module._selected_sports(now, limit=2, secondary_sport="basketball") == [
        (10, "football"), (11, "basketball")
    ]
    assert sync_module._selected_sports(now, limit=2, secondary_sport="tennis") == [
        (10, "football"), (12, "tennis")
    ]


def test_secondary_sport_override_rejects_unknown_sport():
    now = datetime(2026, 12, 9, tzinfo=timezone.utc)
    try:
        sync_module._selected_sports(now, limit=2, secondary_sport="curling")
    except ValueError as exc:
        assert "Unsupported secondary sport" in str(exc)
    else:
        raise AssertionError("Unknown sport override must be rejected")


def test_tennis_competitions_are_mapped_only_to_match_winner():
    assert sync_module.map_competition("tennis", "ATP", "International") == "atp_tour"
    assert sync_module.map_competition("tennis", "WTA", "International") == "wta_tour"
    assert sync_module.map_competition("tennis", "Australian Open", "International") == "grand_slams"
    assert sync_module.map_competition("tennis", "Wimbledon", "International") == "grand_slams"
    from sport_market_registry import COMPETITIONS
    assert COMPETITIONS["atp_tour"]["markets_enabled"] == ["match_winner"]
    assert COMPETITIONS["wta_tour"]["markets_enabled"] == ["match_winner"]
    assert COMPETITIONS["grand_slams"]["markets_enabled"] == ["match_winner"]
