import unittest

from event_identity import canonical_event_id
from moviodds_sync import DEFAULT_COMPETITION_MAPPINGS, MoviOdds, MoviOddsError, normalize_board


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status_code = status
        self.headers = {}

    def raise_for_status(self):
        if self.status_code >= 400:
            import httpx
            request = httpx.Request("GET", "https://moviodds.test/odds")
            response = httpx.Response(self.status_code, request=request)
            raise httpx.HTTPStatusError("bad status", request=request, response=response)

    def json(self):
        return self.payload


class FakeClient:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


def sample_match(sport, league, event_id, group_name, group_id, line, side):
    return {
        "id": event_id, "sport": sport, "league": league,
        "home": "Home Player" if sport == "tennis" else "Home Team",
        "away": "Away Player" if sport == "tennis" else "Away Team",
        "kickoff_utc": "2026-12-16T18:00:00Z", "in_play": False,
        "polled_at": "2026-12-16T12:00:00Z",
        "group_status": {group_id: {"polled_at": "2026-12-16T11:59:00Z"}},
        "quotes": [{
            "fixture_id": event_id, "group_id": group_id, "group_name": group_name,
            "market_id": "market-" + event_id, "sel_id": "selection-" + event_id,
            "line": line, "side": side, "odds_dec": 2.1, "ts": "2026-12-16T11:58:00Z",
        }],
    }


def sample_board():
    return {
        "server_time": "2026-12-16T12:00:00Z",
        "matches": [
            sample_match("basketball", "NBA", "nba-001", "Game", "1453", "To Win", "Home Team"),
            sample_match("tennis", "WTA Tour", "wta-001", "To Win Match", "83", "To Win Match", "Home Player"),
            sample_match("ice_hockey", "NHL", "nhl-001", "Game", "972", "To Win", "Home Team"),
            sample_match("soccer", "Bundesliga", "soccer-001", "Full Time Result", "40", "Full Time Result", "Home"),
            sample_match("american_football", "NFL", "nfl-001", "Game", "100", "To Win", "Home Team"),
        ],
    }


class MoviOddsTests(unittest.TestCase):
    def test_requires_api_key(self):
        with self.assertRaises(MoviOddsError):
            MoviOdds(api_key="")

    def test_api_key_is_sent_in_header_and_default_requests_all_sports(self):
        client = FakeClient(FakeResponse({"server_time": "2026-12-16T12:00:00Z", "matches": []}))
        adapter = MoviOdds(api_key="not-a-real-secret", client=client, base_url="https://moviodds.test")
        adapter.fetch_board()
        self.assertEqual(client.calls[0][1]["headers"]["X-API-Key"], "not-a-real-secret")
        self.assertEqual(client.calls[0][1]["params"], {"sport": "all"})

    def test_normalizes_all_four_target_sports_from_one_board(self):
        snapshot = normalize_board(sample_board(), DEFAULT_COMPETITION_MAPPINGS)
        self.assertEqual(len(snapshot["events"]), 4)
        self.assertEqual(len(snapshot["quotes"]), 4)
        self.assertEqual({event["sport"] for event in snapshot["events"]},
                         {"basketball", "tennis", "ice_hockey", "football"})
        by_sport = {quote["sport"]: quote for quote in snapshot["quotes"]}
        self.assertEqual(by_sport["football"]["selection"], "home")
        self.assertEqual(by_sport["tennis"]["selection"], "Home Player")
        self.assertEqual(by_sport["ice_hockey"]["bookmaker"], "bet365")
        self.assertEqual(by_sport["football"]["market"], "1x2")
        self.assertEqual(by_sport["tennis"]["market"], "match_winner")
        expected = canonical_event_id(
            "football", "ger_bundesliga", "Home Team", "Away Team",
            "2026-12-16T18:00:00+00:00",
        )
        self.assertEqual(
            next(event["event_id"] for event in snapshot["events"] if event["sport"] == "football"),
            expected,
        )
        self.assertEqual(snapshot["sport_counts"]["tennis"]["events"], 1)
        self.assertEqual(snapshot["sport_counts"]["football"]["quotes"], 1)

    def test_moviodds_team_abbreviations_join_canonical_nba_and_nhl_participants(self):
        nba = sample_match("basketball", "NBA", "nba-alias-001", "Game", "1453", "To Win", "Bos Celtics")
        nba["home"], nba["away"] = "Boston Celtics", "Washington Wizards"
        nhl = sample_match("ice_hockey", "NHL", "nhl-alias-001", "Game", "972", "To Win", "Phi Flyers")
        nhl["home"], nhl["away"] = "Philadelphia Flyers", "New York Rangers"
        snapshot = normalize_board({
            "server_time": "2026-12-16T12:00:00Z",
            "matches": [nba, nhl],
        }, DEFAULT_COMPETITION_MAPPINGS)
        selections = {row["sport"]: row["selection"] for row in snapshot["quotes"]}
        self.assertEqual(selections["basketball"], "Boston Celtics")
        self.assertEqual(selections["ice_hockey"], "Philadelphia Flyers")

    def test_only_fresh_supported_main_markets_are_ingested(self):
        payload = sample_board()
        payload["matches"][0]["quotes"].append({
            "fixture_id": "nba-001", "group_id": "1453", "group_name": "Game",
            "market_id": "total", "sel_id": "over", "line": "Total", "side": "Over", "odds_dec": 1.9,
        })
        payload["matches"][0]["quotes"].append({
            "fixture_id": "nba-001", "group_id": "1453", "group_name": "Game",
            "market_id": "suspended", "sel_id": "suspended", "line": "To Win",
            "side": "Home Team", "odds_dec": 1.9, "suspended": True,
        })
        payload["matches"][0]["group_status"]["1453"]["polled_at"] = "2026-12-16T11:30:00Z"
        snapshot = normalize_board(payload, DEFAULT_COMPETITION_MAPPINGS)
        self.assertEqual(len(snapshot["quotes"]), 3)

    def test_unmapped_leagues_are_not_guessed(self):
        payload = sample_board()
        payload["matches"][0]["league"] = "Unknown Basketball League"
        snapshot = normalize_board(payload, DEFAULT_COMPETITION_MAPPINGS)
        self.assertEqual(len(snapshot["events"]), 3)
        self.assertIn("Unknown Basketball League", snapshot["ignored_leagues"])




    def test_moviodds_major_football_aliases_use_registered_competitions(self):
        payload = {
            "server_time": "2026-12-16T12:00:00Z",
            "matches": [
                sample_match("soccer", "Germany Bundesliga I", "ger-001",
                             "Full Time Result", "40", "Full Time Result", "Home"),
                sample_match("soccer", "England Championship", "eng-001",
                             "Full Time Result", "40", "Full Time Result", "Away"),
            ],
        }
        snapshot = normalize_board(payload, DEFAULT_COMPETITION_MAPPINGS)
        self.assertEqual(len(snapshot["events"]), 2)
        self.assertEqual({row["competition_id"] for row in snapshot["events"]},
                         {"ger_bundesliga", "eng_championship"})
        self.assertEqual({row["selection"] for row in snapshot["quotes"]}, {"home", "away"})

    def test_moviodds_challenger_tournaments_map_to_registered_tennis(self):
        payload = {
            "server_time": "2026-12-16T12:00:00Z",
            "matches": [
                sample_match("tennis", "Challenger Blumenau", "atp-ch-001",
                             "To Win Match", "83", "To Win Match", "Home Player"),
                sample_match("tennis", "WTA 125 Limoges", "wta-125-001",
                             "To Win Match", "83", "To Win Match", "Home Player"),
            ],
        }
        snapshot = normalize_board(payload, DEFAULT_COMPETITION_MAPPINGS)
        self.assertEqual(len(snapshot["events"]), 2)
        self.assertEqual({row["competition_id"] for row in snapshot["events"]},
                         {"atp_tour", "wta_tour"})
        self.assertEqual(len(snapshot["quotes"]), 2)

    def test_mapped_but_unregistered_competition_is_ignored(self):
        payload = sample_board()
        payload["matches"].append(
            sample_match("ice_hockey", "KHL", "khl-001", "Game", "972", "To Win", "Home Team")
        )
        mappings = dict(DEFAULT_COMPETITION_MAPPINGS)
        mappings["KHL"] = "khl"
        snapshot = normalize_board(payload, mappings)
        self.assertEqual(len(snapshot["events"]), 4)
        self.assertIn("KHL", snapshot["ignored_leagues"])

    def test_non_target_sports_are_ignored(self):
        snapshot = normalize_board(sample_board(), DEFAULT_COMPETITION_MAPPINGS)
        self.assertNotIn("american_football", {event["sport"] for event in snapshot["events"]})

    def test_warming_board_is_rejected(self):
        client = FakeClient(FakeResponse({"warming": True, "matches": []}))
        adapter = MoviOdds(api_key="x", client=client)
        with self.assertRaises(MoviOddsError):
            adapter.fetch_board()


if __name__ == "__main__":
    unittest.main()
