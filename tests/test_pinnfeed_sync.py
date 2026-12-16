from datetime import datetime, timedelta, timezone

from sports_market_store import connect, list_market_quotes
from pinnfeed_sync import ingest_payload, normalize_snapshot


def sample_payload():
    now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    updated = (now - timedelta(minutes=2)).isoformat()
    cutoff = (now + timedelta(hours=3)).isoformat()
    start = (now + timedelta(hours=4)).isoformat()
    return now, {
        "asOf": now.isoformat(),
        "events": [
            {
                "id": 1001, "sport": "soccer",
                "league": {"id": 1, "name": "Premier League", "group": "England"},
                "home": "Arsenal", "away": "Chelsea", "startTime": start,
                "live": False,
                "markets": [
                    {"type": "moneyline", "main": True, "live": False,
                     "cutoffAt": cutoff, "updatedAt": updated, "line": None,
                     "outcomes": [
                         {"name": "home", "decimal": 2.1},
                         {"name": "draw", "decimal": 3.4},
                         {"name": "away", "decimal": 3.6},
                     ]},
                    {"type": "total", "main": True, "live": False,
                     "cutoffAt": cutoff, "updatedAt": updated, "line": 2.5,
                     "outcomes": [
                         {"name": "over", "decimal": 1.9, "points": 2.5},
                         {"name": "under", "decimal": 1.9, "points": 2.5},
                     ]},
                ],
            },
            {
                "id": 2002, "sport": "tennis",
                "league": {"id": 2, "name": "WTA Tour", "group": "Women"},
                "home": "Player A", "away": "Player B", "startTime": start,
                "live": False,
                "markets": [
                    {"type": "moneyline", "main": True, "live": False,
                     "cutoffAt": cutoff, "updatedAt": updated, "line": None,
                     "outcomes": [
                         {"name": "home", "decimal": 1.8},
                         {"name": "away", "decimal": 2.0},
                     ]},
                    {"type": "total", "main": True, "live": False,
                     "cutoffAt": cutoff, "updatedAt": updated, "line": 21.5,
                     "outcomes": [
                         {"name": "over", "decimal": 1.9, "points": 21.5},
                         {"name": "under", "decimal": 1.9, "points": 21.5},
                     ]},
                ],
            },
        ],
    }


def test_normalize_pinnfeed_soccer_and_tennis_main_markets():
    now, payload = sample_payload()
    result = normalize_snapshot(payload, now=now)

    assert len(result["events"]) == 2
    assert {event["sport"] for event in result["events"]} == {"football", "tennis"}
    assert {event["competition_id"] for event in result["events"]} == {
        "eng_premier_league", "wta_tour"
    }
    assert any(q["market"] == "1x2" and q["selection"] == "Draw" for q in result["quotes"])
    assert any(q["market"] == "totals" and q["point"] == 2.5 for q in result["quotes"])
    assert any(q["market"] == "match_winner" and q["selection"] == "Player A" for q in result["quotes"])
    assert all(q["provider"] == "pinnfeed" and q["bookmaker"] == "pinnacle" for q in result["quotes"])
    assert {q["captured_at"] for q in result["quotes"]} == {payload["asOf"]}


def test_ingest_pinnfeed_quotes_into_normalized_store(tmp_path):
    now, payload = sample_payload()
    connection = connect(str(tmp_path / "sports.sqlite3"))
    try:
        report = ingest_payload(connection, payload, now=now)
        assert report["events_inserted"] == 2
        assert report["quotes_inserted"] == 9
        normalized = normalize_snapshot(payload, now=now)
        soccer_event = next(event for event in normalized["events"] if event["sport"] == "football")
        tennis_event = next(event for event in normalized["events"] if event["sport"] == "tennis")
        soccer = list_market_quotes(connection, soccer_event["event_id"], include_payload=False)
        tennis = list_market_quotes(connection, tennis_event["event_id"], include_payload=False)
        assert len(soccer) == 5
        assert len(tennis) == 4
    finally:
        connection.close()




def test_pinnfeed_refresh_reobserves_unchanged_prices_at_new_free_snapshot_time(tmp_path):
    now, payload = sample_payload()
    connection = connect(str(tmp_path / "sports.sqlite3"))
    try:
        first = ingest_payload(connection, payload, now=now)
        assert first["quotes_inserted"] == 9

        # The provider's price update time stays fixed, but the next Free
        # snapshot is a new observation and must become fresh for the pipeline.
        later = now + timedelta(minutes=10)
        payload["asOf"] = later.isoformat()
        second = ingest_payload(connection, payload, now=later)
        assert second["quotes_normalized"] == 9
        assert second["quotes_inserted"] == 9

        normalized = normalize_snapshot(payload, now=later)
        event = next(row for row in normalized["events"] if row["sport"] == "tennis")
        rows = list_market_quotes(connection, event["event_id"], include_payload=False)
        assert len(rows) == 8
        assert {row["captured_at"] for row in rows} == {
            now.isoformat(), later.isoformat()
        }
    finally:
        connection.close()

def test_skip_stale_or_closed_pinnfeed_markets():
    now, payload = sample_payload()
    market = payload["events"][0]["markets"][0]
    market["cutoffAt"] = (now - timedelta(minutes=1)).isoformat()
    result = normalize_snapshot(payload, now=now)
    assert not any(q["event_id"] == "pinnfeed:1001" and q["market"] == "1x2" for q in result["quotes"])


def test_sync_rejects_paid_or_unconfirmed_realtime_plan(monkeypatch, tmp_path):
    import json
    import pinnfeed_sync

    now, payload = sample_payload()

    class Response:
        headers = {"X-Data-Delay-Seconds": "0"}
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self):
            return json.dumps(payload).encode()

    requested = {}
    def fake_urlopen(request, timeout):
        requested["url"] = request.full_url
        return Response()

    monkeypatch.setattr(pinnfeed_sync, "urlopen", fake_urlopen)
    connection = connect(str(tmp_path / "paid-plan.sqlite3"))
    try:
        report = pinnfeed_sync.sync(connection=connection, api_key="test-key", now=now)
        assert report["status"] == "free_plan_delay_not_confirmed"
        assert report["data_delay_seconds"] == 0
        assert report["events_inserted"] == 0
        assert report["quotes_inserted"] == 0
        from urllib.parse import parse_qs, urlsplit
        query = parse_qs(urlsplit(requested["url"]).query)
        assert query["sport"] == ["basketball,hockey"]
        assert query["market"] == ["moneyline,spread,total"]
        assert query["live"] == ["false"]
    finally:
        connection.close()

def test_pinnfeed_maps_challenger_and_wta_125_to_shared_competitions():
    from pinnfeed_sync import _competition

    assert _competition({"sport": "tennis", "league": {"name": "Challenger Blumenau", "group": "ATP"}}) == (
        "tennis", "atp_tour"
    )
    assert _competition({"sport": "tennis", "league": {"name": "WTA 125 Limoges", "group": "Women"}}) == (
        "tennis", "wta_tour"
    )




def test_pinnfeed_normalizes_basketball_and_hockey_free_sports():
    from pinnfeed_sync import normalize_snapshot

    now, payload = sample_payload()
    updated = (now - timedelta(minutes=2)).isoformat()
    cutoff = (now + timedelta(hours=3)).isoformat()
    start = (now + timedelta(hours=4)).isoformat()

    payload["events"].extend([
        {
            "id": 3003, "sport": "basketball",
            "league": {"id": 3, "name": "NBA", "group": "USA"},
            "home": "Boston Celtics", "away": "New York Knicks", "startTime": start,
            "live": False,
            "markets": [
                {"type": "moneyline", "main": True, "live": False, "cutoffAt": cutoff,
                 "updatedAt": updated, "line": None,
                 "outcomes": [{"name": "home", "decimal": 1.8}, {"name": "away", "decimal": 2.0}]},
                {"type": "spread", "main": True, "live": False, "cutoffAt": cutoff,
                 "updatedAt": updated, "line": -4.5,
                 "outcomes": [{"name": "home", "decimal": 1.9}, {"name": "away", "decimal": 1.9}]},
                {"type": "total", "main": True, "live": False, "cutoffAt": cutoff,
                 "updatedAt": updated, "line": 220.5,
                 "outcomes": [{"name": "over", "decimal": 1.9, "points": 220.5},
                              {"name": "under", "decimal": 1.9, "points": 220.5}]},
            ],
        },
        {
            "id": 4004, "sport": "hockey",
            "league": {"id": 4, "name": "National Hockey League", "group": "North America"},
            "home": "Toronto Maple Leafs", "away": "Montreal Canadiens", "startTime": start,
            "live": False,
            "markets": [
                {"type": "moneyline", "main": True, "live": False, "cutoffAt": cutoff,
                 "updatedAt": updated, "line": None,
                 "outcomes": [{"name": "home", "decimal": 1.7}, {"name": "away", "decimal": 2.1}]},
                {"type": "spread", "main": True, "live": False, "cutoffAt": cutoff,
                 "updatedAt": updated, "line": -1.5,
                 "outcomes": [{"name": "home", "decimal": 2.0}, {"name": "away", "decimal": 1.8}]},
                {"type": "total", "main": True, "live": False, "cutoffAt": cutoff,
                 "updatedAt": updated, "line": 6.5,
                 "outcomes": [{"name": "over", "decimal": 1.9, "points": 6.5},
                              {"name": "under", "decimal": 1.9, "points": 6.5}]},
            ],
        },
    ])

    result = normalize_snapshot(payload, now=now)
    added_events = [row for row in result["events"] if row["sport"] in {"basketball", "ice_hockey"}]
    added_quotes = [row for row in result["quotes"] if row["sport"] in {"basketball", "ice_hockey"}]
    assert {(row["sport"], row["competition_id"]) for row in added_events} == {
        ("basketball", "nba"), ("ice_hockey", "nhl")
    }
    assert {row["market"] for row in added_quotes if row["sport"] == "basketball"} == {
        "moneyline", "spread", "game_totals"
    }
    assert {row["market"] for row in added_quotes if row["sport"] == "ice_hockey"} == {
        "moneyline", "puck_line", "game_totals"
    }
    assert all(row["bookmaker"] == "pinnacle" for row in added_quotes)
