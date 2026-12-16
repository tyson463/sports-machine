import json
from datetime import datetime, timezone

import httpx

from sports_market_store import connect
from tennis_api_sync import normalize_snapshot, sync

NOW = datetime(2026, 12, 16, 6, 50, tzinfo=timezone.utc)


def _payload(as_of="2026-12-16T06:49:00Z"):
    return {
        "success": True,
        "matches": [{
            "matchId": 501,
            "date": "2026-12-16T10:00:00Z",
            "type": "atp",
            "tournament": {"name": "ATP Challenger Brisbane", "rankId": 1},
            "player1": {
                "id": 11, "name": "Player Alpha", "odd": "1.91",
                "oddBookmaker": "Marathonbet",
            },
            "player2": {
                "id": 22, "name": "Player Beta", "odd": "2.02",
                "oddBookmaker": "Marathonbet",
            },
            "odds": {
                "bookmaker": "Pinnacle",
                "id1_o": 22, "id2_o": 11,
                "k1": 2.02, "k2": 1.91,
            },
            "preMatchOdds": {"player1": 1.91, "player2": 2.02, "asOf": as_of, "updatedAt": None},
        }],
    }


def test_normalize_snapshot_ingests_fresh_marathonbet_and_pinnacle_prices():
    result = normalize_snapshot(_payload(), now=NOW)
    assert len(result["events"]) == 1
    assert result["events"][0]["sport"] == "tennis"
    assert result["events"][0]["competition_id"] == "atp_tour"
    assert len(result["quotes"]) == 4
    assert {row["bookmaker"] for row in result["quotes"]} == {"marathonbet", "pinnacle"}
    assert {row["market"] for row in result["quotes"]} == {"match_winner"}
    assert {row["selection"] for row in result["quotes"]} == {"Player Alpha", "Player Beta"}
    assert {row["captured_at"] for row in result["quotes"]} == {"2026-12-16T06:49:00+00:00"}
    pinnacle = {row["selection"]: row["odds"] for row in result["quotes"] if row["bookmaker"] == "pinnacle"}
    assert pinnacle == {"Player Alpha": 1.91, "Player Beta": 2.02}




def test_normalize_snapshot_rejects_pinnacle_prices_with_unmatched_player_ids():
    payload = _payload()
    payload["matches"][0]["odds"]["id1_o"] = 999
    result = normalize_snapshot(payload, now=NOW)
    assert len(result["quotes"]) == 2
    assert {row["bookmaker"] for row in result["quotes"]} == {"marathonbet"}
    assert result["stats"]["invalid_pinnacle_mapping"] == 1


def test_normalize_snapshot_keeps_marathonbet_when_pinnacle_is_unavailable():
    payload = _payload()
    payload["matches"][0].pop("odds")
    result = normalize_snapshot(payload, now=NOW)
    assert len(result["quotes"]) == 2
    assert {row["bookmaker"] for row in result["quotes"]} == {"marathonbet"}
    assert result["stats"]["missing_pinnacle_odds"] == 1

def test_normalize_snapshot_rejects_stale_or_unstamped_odds():
    stale = normalize_snapshot(_payload("2026-12-16T06:30:00Z"), now=NOW)
    assert len(stale["events"]) == 1
    assert stale["quotes"] == []
    assert stale["stats"]["stale_odds"] == 1

    missing = _payload()
    missing["matches"][0]["preMatchOdds"]["asOf"] = None
    no_timestamp = normalize_snapshot(missing, now=NOW)
    assert no_timestamp["quotes"] == []
    assert no_timestamp["stats"]["stale_odds"] == 1


def test_normalize_snapshot_maps_wta_and_grand_slams():
    wta = _payload()
    wta["matches"][0]["type"] = "wta"
    assert normalize_snapshot(wta, now=NOW)["events"][0]["competition_id"] == "wta_tour"

    slam = _payload()
    slam["matches"][0]["tournament"] = {"name": "Australian Open", "rankId": 4}
    assert normalize_snapshot(slam, now=NOW)["events"][0]["competition_id"] == "grand_slams"


def test_sync_ingests_one_request_and_persists_daily_usage(tmp_path):
    connection = connect(":memory:")
    calls = []

    def handler(request):
        calls.append(request)
        assert request.url.path == "/tennis/v2/upcoming/matches"
        assert request.url.params["include"] == "preMatchOdds,metadata"
        assert request.headers["X-RapidAPI-Key"] == "test-key"
        assert request.headers["X-RapidAPI-Host"] == "tennis-api-atp-wta-itf.p.rapidapi.com"
        return httpx.Response(200, json=_payload())

    client = httpx.Client(transport=httpx.MockTransport(handler))
    usage_path = tmp_path / "tennis_api_usage.json"
    report = sync(
        connection=connection, api_key="test-key", now=NOW,
        client=client, usage_path=usage_path,
    )
    assert report["status"] == "ingested"
    assert report["requests_made"] == 1
    assert report["requests_remaining"] == 47
    assert report["events_received"] == 1
    assert report["quotes_received"] == 4
    assert report["quotes_by_bookmaker"] == {"marathonbet": 2, "pinnacle": 2}
    assert len(calls) == 1
    usage = json.loads(usage_path.read_text())
    assert usage == {"date_utc": "2026-12-16", "requests": 1}
    client.close()
    connection.close()


def test_sync_stops_before_the_49th_daily_request(tmp_path):
    connection = connect(":memory:")
    usage_path = tmp_path / "tennis_api_usage.json"
    usage_path.write_text(json.dumps({"date_utc": "2026-12-16", "requests": 48}))
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=_payload())

    client = httpx.Client(transport=httpx.MockTransport(handler))
    report = sync(
        connection=connection, api_key="test-key", now=NOW,
        client=client, usage_path=usage_path,
    )
    assert report["status"] == "quota_budget_reached"
    assert report["requests_made"] == 0
    assert report["requests_remaining"] == 0
    assert calls == []
    client.close()
    connection.close()


def test_sync_without_key_does_not_request_or_consume_quota(tmp_path):
    connection = connect(":memory:")
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=_payload())

    client = httpx.Client(transport=httpx.MockTransport(handler))
    report = sync(
        connection=connection, api_key="", now=NOW,
        client=client, usage_path=tmp_path / "usage.json",
    )
    assert report["status"] == "not_configured"
    assert report["requests_made"] == 0
    assert calls == []
    client.close()
    connection.close()
