import copy
import unittest

from moviodds_sync import (
    DEFAULT_COMPETITION_MAPPINGS, MoviOdds, MoviOddsError, normalize_board,
)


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


def sample_board():
    return {
        "server_time": "2026-12-12T12:00:00Z",
        "matches": [{
            "id": "nba-001",
            "sport": "basketball",
            "league": "NBA",
            "home": "Boston Celtics",
            "away": "New York Knicks",
            "kickoff_utc": "2026-12-12T18:00:00Z",
            "in_play": False,
            "polled_at": "2026-12-12T11:59:00Z",
            "group_status": {
                "1453": {"polled_at": "2026-12-12T11:59:00Z"},
                "1454": {"polled_at": "2026-12-12T11:59:00Z"},
                "1455": {"polled_at": "2026-12-12T10:00:00Z", "stale": True},
            },
            "quotes": [
                {"fixture_id": "nba-001", "group_id": "1453", "group_name": "Game",
                 "market_id": "m1", "sel_id": "s1", "line": "To Win", "side": "Boston Celtics",
                 "odds_dec": 1.8, "ts": "2026-12-12T11:58:00Z"},
                {"fixture_id": "nba-001", "group_id": "1454", "group_name": "Game",
                 "market_id": "m2", "sel_id": "s2", "side": "Over", "line": "Total",
                 "odds_dec": 1.9, "ts": "2026-12-12T11:58:00Z"},
                {"fixture_id": "nba-001", "group_id": "1455", "group_name": "Game",
                 "market_id": "m3", "sel_id": "s3", "line": "To Win", "side": "New York Knicks",
                 "odds_dec": 2.1, "ts": "2026-12-12T11:58:00Z"},
                {"fixture_id": "nba-001", "group_id": "1453", "group_name": "Game",
                 "market_id": "m4", "sel_id": "s4", "line": "To Win", "side": "Boston Celtics",
                 "odds_dec": 1.8, "suspended": True, "ts": "2026-12-12T11:58:00Z"},
            ],
        }],
    }


class MoviOddsTests(unittest.TestCase):
    def test_requires_api_key(self):
        with self.assertRaises(MoviOddsError):
            MoviOdds(api_key="")

    def test_api_key_is_sent_in_header(self):
        client = FakeClient(FakeResponse({"server_time": "2026-12-12T12:00:00Z", "matches": []}))
        adapter = MoviOdds(api_key="not-a-real-secret", client=client, base_url="https://moviodds.test")
        adapter.fetch_board("basketball")
        self.assertEqual(client.calls[0][1]["headers"]["X-API-Key"], "not-a-real-secret")
        self.assertEqual(client.calls[0][1]["params"], {"sport": "basketball"})

    def test_only_explicit_nba_mapping_and_fresh_supported_markets_ingest(self):
        snapshot = normalize_board(sample_board(), {"NBA": "nba"})
        self.assertEqual(len(snapshot["events"]), 1)
        self.assertEqual(len(snapshot["quotes"]), 1)
        self.assertEqual(snapshot["events"][0]["provider"], "moviodds")
        self.assertEqual(snapshot["quotes"][0]["provider"], "moviodds")
        self.assertEqual(snapshot["quotes"][0]["bookmaker"], "bet365")
        self.assertEqual(snapshot["quotes"][0]["market"], "moneyline")
        self.assertEqual(snapshot["quotes"][0]["selection"], "Boston Celtics")

    def test_default_mappings_cover_all_registered_movi_odds_basketball_leagues(self):
        self.assertEqual(DEFAULT_COMPETITION_MAPPINGS, {
            "NBA": "nba",
            "Euroleague": "euroleague",
            "NCAAB": "ncaa_mens",
            "WNCAAB": "ncaa_womens",
        })
        base = sample_board()["matches"][0]
        matches = []
        for index, league in enumerate(DEFAULT_COMPETITION_MAPPINGS, 1):
            match = copy.deepcopy(base)
            match["id"] = f"basketball-{index}"
            match["league"] = league
            matches.append(match)
        payload = {"server_time": "2026-12-12T12:00:00Z", "matches": matches}
        snapshot = normalize_board(payload, DEFAULT_COMPETITION_MAPPINGS)
        self.assertEqual(len(snapshot["events"]), 4)
        self.assertEqual(len(snapshot["quotes"]), 4)
        self.assertEqual(
            {event["competition_id"] for event in snapshot["events"]},
            set(DEFAULT_COMPETITION_MAPPINGS.values()),
        )

    def test_unmapped_leagues_are_not_guessed(self):
        snapshot = normalize_board(sample_board(), {"NBA": "nba"})
        self.assertEqual(snapshot["ignored_leagues"], [])
        snapshot = normalize_board(sample_board(), {"EuroLeague": "euroleague"})
        self.assertEqual(snapshot["events"], [])
        self.assertEqual(snapshot["ignored_leagues"], ["NBA"])

    def test_unknown_market_and_stale_or_suspended_quotes_are_skipped(self):
        payload = sample_board()
        payload["matches"][0]["quotes"].append({
            "fixture_id": "nba-001", "group_id": "999", "group_name": "Unknown Special",
            "market_id": "m9", "sel_id": "s9", "label": "Yes", "odds_dec": 3.0,
        })
        snapshot = normalize_board(payload, {"NBA": "nba"})
        self.assertEqual(len(snapshot["quotes"]), 1)

    def test_missing_market_read_time_is_not_assumed_fresh(self):
        payload = sample_board()
        payload["matches"][0]["group_status"] = {}
        snapshot = normalize_board(payload, {"NBA": "nba"})
        self.assertEqual(snapshot["quotes"], [])

    def test_warming_board_is_rejected(self):
        client = FakeClient(FakeResponse({"warming": True, "matches": []}))
        adapter = MoviOdds(api_key="x", client=client)
        with self.assertRaises(MoviOddsError):
            adapter.fetch_board("basketball")


if __name__ == "__main__":
    unittest.main()
