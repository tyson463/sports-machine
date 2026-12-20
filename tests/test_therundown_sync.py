from datetime import datetime, timedelta, timezone
import json

import httpx
import pytest

from sports_market_store import connect, list_market_quotes
from sport_market_registry import COMPETITIONS
from event_identity import canonical_event_id
from therundown_sync import (
    AFFILIATES,
    CORE_ROTATION_COUNT,
    MARKET_BY_SPORT,
    SPORT_ROTATION,
    american_to_decimal,
    normalize_snapshot,
    selected_sport,
    sync,
    sync_core_set,
)


NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
UPDATED = "2026-12-16T11:58:00Z"
RUNDOWN_EVENT_ID = canonical_event_id(
    "basketball", "nba", "Home City Lions", "Away City Wolves",
    "2026-12-16T16:00:00+00:00",
)


def _payload():
    return {
        "events": [{
            "event_id": "event-1",
            "sport_id": 4,
            "event_date": "2026-12-16T16:00:00Z",
            "teams": [
                {"name": "Away City", "mascot": "Wolves", "is_away": True, "team_id": 2},
                {"name": "Home City", "mascot": "Lions", "is_home": True, "team_id": 1},
            ],
            "score": {"event_status": "STATUS_SCHEDULED"},
            "markets": [
                {"market_id": 1, "name": "moneyline", "participants": [
                    {"name": "Home City Lions", "lines": [{"prices": {
                        "19": {"price": -110, "updated_at": UPDATED},
                        "22": {"price": -112, "updated_at": UPDATED},
                        "23": {"price": -108, "updated_at": UPDATED},
                    }}]},
                    {"name": "Away City Wolves", "lines": [{"prices": {
                        "19": {"price": 100, "updated_at": UPDATED},
                        "22": {"price": 102, "updated_at": UPDATED},
                        "23": {"price": 105, "updated_at": UPDATED},
                    }}]},
                ]},
                {"market_id": 2, "name": "handicap", "participants": [
                    {"name": "Home City Lions", "lines": [{"value": "-1.5", "prices": {
                        "19": {"price": -114, "updated_at": UPDATED},
                        "22": {"price": -112, "updated_at": UPDATED},
                        "23": {"price": -110, "updated_at": UPDATED},
                    }}]},
                ]},
                {"market_id": 3, "name": "totals", "participants": [
                    {"name": "Over", "lines": [{"value": "217.5", "prices": {
                        "19": {"price": -110, "updated_at": UPDATED},
                        "22": {"price": -115, "updated_at": UPDATED},
                        "23": {"price": -112, "updated_at": UPDATED},
                    }}]},
                ]},
            ],
        }]
    }




def _sports_dates(*sport_ids):
    stamp = int(datetime(2026, 12, 16, 16, 0, tzinfo=timezone.utc).timestamp())
    return {str(sport_id): {"dates": [stamp]} for sport_id in sport_ids}


def _market_counts():
    return {"4": [
        {"id": 1, "name": "Money Line", "event_count": 2, "open_event_count": 2},
        {"id": 2, "name": "Handicap", "event_count": 2, "open_event_count": 2},
        {"id": 3, "name": "Totals", "event_count": 2, "open_event_count": 2},
    ]}


def test_american_odds_convert_to_decimal():
    assert american_to_decimal(100) == 2.0
    assert american_to_decimal(-100) == 2.0
    assert american_to_decimal(-110) == pytest.approx(1.909090909)


@pytest.mark.parametrize("value", [0, "bad", float("inf"), float("nan")])
def test_invalid_american_odds_are_rejected(value):
    with pytest.raises(ValueError):
        american_to_decimal(value)


def test_rotation_is_deterministic_and_competitions_are_registered():
    first, index = selected_sport(run_number=0)
    second, next_index = selected_sport(run_number=1)
    assert first == SPORT_ROTATION[0]
    assert second == SPORT_ROTATION[1]
    assert next_index == index + 1
    assert selected_sport(sport_id=4)[0][2] == "nba"
    assert selected_sport(rotation_index=2)[0][2] == "wta_tour"
    core_sports = {"basketball", "tennis", "ice_hockey", "football"}
    assert CORE_ROTATION_COUNT == 5
    assert all(row[1] in core_sports for row in SPORT_ROTATION[:18])
    assert SPORT_ROTATION[0][2] == "nba"
    assert SPORT_ROTATION[1][2] == "nhl"
    assert SPORT_ROTATION[2][2] == "wta_tour"
    assert SPORT_ROTATION[3][2] == "ger_bundesliga"
    assert SPORT_ROTATION[4][2] == "atp_tour"
    assert SPORT_ROTATION[5][2] == "eng_premier_league"
    assert {row[1] for row in SPORT_ROTATION[:5]} == core_sports | {"tennis"}
    assert selected_sport(sport_id=17)[0][2] == "uefa_europa_league"
    assert "3" not in AFFILIATES
    assert all(row[2] in COMPETITIONS for row in SPORT_ROTATION)
    assert MARKET_BY_SPORT["basketball"] == {
        "1": "moneyline", "2": "spread", "3": "game_totals"
    }


def test_normalize_snapshot_maps_winner_spread_and_total_markets():
    result = normalize_snapshot(
        _payload(), sport_id=4, sport="basketball", competition_id="nba",
        competition_name="NBA", fetched_at=NOW, now=NOW,
    )
    assert len(result["events"]) == 1
    assert len(result["quotes"]) == 12
    assert {row["bookmaker"] for row in result["quotes"]} == {
        "DraftKings", "BetMGM", "FanDuel"
    }
    assert {row["market"] for row in result["quotes"]} == {
        "moneyline", "spread", "game_totals"
    }
    assert result["events"][0]["participant_a"] == "Home City Lions"
    assert result["events"][0]["participant_b"] == "Away City Wolves"
    assert all(row["captured_at"].endswith("+00:00") for row in result["quotes"])


def test_undated_or_closed_prices_are_not_marked_fresh():
    payload = _payload()
    prices = payload["events"][0]["markets"][0]["participants"][0]["lines"][0]["prices"]
    prices["19"] = {"price": -110}
    prices["22"] = {"price": -112, "updated_at": UPDATED, "closed_at": UPDATED}
    result = normalize_snapshot(
        payload, sport_id=4, sport="basketball", competition_id="nba",
        competition_name="NBA", fetched_at=NOW, now=NOW,
    )
    assert len(result["quotes"]) == 10
    assert result["rejected_quotes"] == 1


def test_live_and_finished_events_are_not_ingested():
    payload = _payload()
    payload["events"][0]["score"]["event_status"] = "STATUS_IN_PROGRESS"
    result = normalize_snapshot(
        payload, sport_id=4, sport="basketball", competition_id="nba",
        competition_name="NBA", fetched_at=NOW, now=NOW,
    )
    assert result["events"] == []
    assert result["quotes"] == []


def test_sync_uses_free_preflight_then_one_bounded_snapshot(tmp_path):
    connection = connect(":memory:")
    calls = []

    def handler(request):
        calls.append(request)
        assert request.headers["X-TheRundown-Key"] == "secret"
        if request.url.path.endswith("/sports/dates"):
            assert request.url.params["sport_ids"] == "4,23,24,32"
            return httpx.Response(200, json=_sports_dates(4))
        if "/markets/" in request.url.path:
            assert request.url.params["market_ids"] == "1,2,3"
            assert request.url.params["include_counts"] == "1"
            return httpx.Response(200, json=_market_counts())
        assert request.url.params["affiliate_ids"] == "19,22,23"
        assert request.url.params["main_line"] == "true"
        return httpx.Response(200, headers={"X-Data-Delay-Seconds": "300", "X-Datapoints": "42"}, json=_payload())

    client = httpx.Client(transport=httpx.MockTransport(handler))
    report = sync(
        connection=connection, api_key="secret", now=NOW,
        sport_id=4, client=client, usage_path=tmp_path / "usage.json",
        sleep_fn=lambda _: None,
    )
    assert report["status"] == "ingested"
    assert report["requests_made"] == 3
    assert report["data_points_billed"] == 42
    assert report["estimated_datapoints"] > 0
    assert report["events_inserted"] == 1
    assert report["quotes_inserted"] == 12
    assert len(calls) == 3
    rows = list_market_quotes(connection, RUNDOWN_EVENT_ID, include_payload=False)
    assert len(rows) == 12
    usage = json.loads((tmp_path / "usage.json").read_text())
    assert usage["daily_datapoints"] == 42
    assert usage["monthly_datapoints"] == 42
    client.close()
    connection.close()


def test_quota_guard_skips_snapshot_before_daily_budget(tmp_path):
    connection = connect(":memory:")
    def handler(request):
        if request.url.path.endswith("/sports/dates"):
            return httpx.Response(200, json=_sports_dates(4))
        assert "/markets/" in request.url.path
        return httpx.Response(200, json=_market_counts())

    client = httpx.Client(transport=httpx.MockTransport(handler))
    usage_path = tmp_path / "usage.json"
    usage_path.write_text(json.dumps({
        "day": NOW.date().isoformat(),
        "month": NOW.strftime("%Y-%m"),
        "daily_datapoints": 17_990,
        "monthly_datapoints": 10_000,
    }))
    report = sync(
        connection=connection, api_key="secret", now=NOW,
        sport_id=4, client=client, usage_path=usage_path,
        sleep_fn=lambda _: None,
    )
    assert report["status"] == "quota_budget_reached"
    assert report["requests_made"] == 2
    client.close()
    connection.close()


def test_no_event_preflight_skips_to_next_active_sport(tmp_path):
    connection = connect(":memory:")
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path.endswith("/sports/dates"):
            sport_ids = request.url.params["sport_ids"].split(",")
            return httpx.Response(200, json=_sports_dates(*[int(value) for value in sport_ids]))
        if "/markets/" in request.url.path:
            provider_sport_id = request.url.path.split("/sports/")[1].split("/")[0]
            if provider_sport_id == "4":
                return httpx.Response(200, json={"4": [
                    {"id": 1, "event_count": 0, "open_event_count": 0},
                    {"id": 2, "event_count": 0, "open_event_count": 0},
                    {"id": 3, "event_count": 0, "open_event_count": 0},
                ]})
            assert provider_sport_id == "6"
            return httpx.Response(200, json={"6": [
                {"id": 1, "event_count": 2, "open_event_count": 2},
                {"id": 2, "event_count": 2, "open_event_count": 2},
                {"id": 3, "event_count": 2, "open_event_count": 2},
            ]})
        assert "/sports/6/events/" in request.url.path
        return httpx.Response(200, headers={"X-Data-Delay-Seconds": "300", "X-Datapoints": "42"}, json=_payload())

    client = httpx.Client(transport=httpx.MockTransport(handler))
    usage_path = tmp_path / "usage.json"
    report = sync(
        connection=connection, api_key="secret", now=NOW,
        client=client, usage_path=usage_path, sleep_fn=lambda _: None,
    )
    assert report["status"] == "ingested"
    assert report["sport_id"] == 6
    assert report["sport"] == "ice_hockey"
    assert report["sports_checked"] == 2
    assert report["requests_made"] == 5
    assert len(calls) == 5
    usage = json.loads(usage_path.read_text())
    assert usage["next_rotation_index"] == 2
    assert usage["requests"] == 5
    client.close()
    connection.close()

def test_budget_fallback_keeps_winner_market_when_three_markets_wont_fit(tmp_path):
    connection = connect(":memory:")
    def handler(request):
        if request.url.path.endswith("/sports/dates"):
            return httpx.Response(200, json=_sports_dates(4))
        if "/markets/" in request.url.path:
            return httpx.Response(200, json=_market_counts())
        assert request.url.params["market_ids"] == "1"
        return httpx.Response(200, headers={"X-Data-Delay-Seconds": "300", "X-Datapoints": "18"}, json=_payload())

    client = httpx.Client(transport=httpx.MockTransport(handler))
    usage_path = tmp_path / "usage.json"
    usage_path.write_text(json.dumps({
        "day": NOW.date().isoformat(),
        "month": NOW.strftime("%Y-%m"),
        "daily_datapoints": 12_480,
        "monthly_datapoints": 0,
    }))
    report = sync(
        connection=connection, api_key="secret", now=NOW,
        sport_id=4, client=client, usage_path=usage_path,
        sleep_fn=lambda _: None,
    )
    assert report["status"] == "ingested"
    assert report["market_ids_used"] == ["1"]
    assert report["quotes_received"] == 6
    client.close()
    connection.close()


def test_sync_skips_without_key_and_does_not_request():
    report = sync(api_key="", now=NOW, sport_id=4)
    assert report["status"] == "not_configured"
    assert report["requests_made"] == 0


def test_sync_core_set_refreshes_core_sports_and_one_rotating_secondary_competition(tmp_path):
    calls = []

    def fake_sync(**kwargs):
        calls.append(kwargs)
        sport_id = kwargs.get("sport_id")
        if sport_id is None:
            sport_id = SPORT_ROTATION[kwargs["run_number"]][0]
        if sport_id == 38:
            return {
                "status": "no_events",
                "sport_id": sport_id,
                "sports_checked": 1,
                "requests_made": 3,
                "data_points_billed": 0,
                "estimated_datapoints": 0,
                "events_seen": 0,
                "events_received": 0,
                "events_inserted": 0,
                "quotes_received": 0,
                "quotes_inserted": 0,
                "rejected_quotes": 0,
                "bookmakers_received": [],
                "market_ids_used": [],
                "daily_datapoints_before": 0,
                "monthly_datapoints_before": 0,
                "daily_budget": 20_000,
            }
        events = 2 if sport_id in (4, 6) else (0 if sport_id == 38 else 1)
        quotes_per_event = 6
        points_per_event = 8 if sport_id in (4, 6, 11) else (6 if sport_id in (38, 39) else (8 if sport_id == 13 else 0))
        quotes = quotes_per_event * events
        points = points_per_event * events
        return {
            "status": "ingested",
            "sport_id": sport_id,
            "sports_checked": 1,
            "requests_made": 3 + events,
            "data_points_billed": points,
            "estimated_datapoints": points + 3,
            "events_seen": events,
            "events_received": events,
            "events_inserted": events,
            "quotes_received": quotes,
            "quotes_inserted": quotes,
            "rejected_quotes": 0,
            "bookmakers_received": ["DraftKings", "BetMGM", "FanDuel"],
            "market_ids_used": kwargs["market_ids"],
            "daily_datapoints_before": 0,
            "monthly_datapoints_before": 0,
            "daily_budget": 20_000,
        }

    usage_path = tmp_path / "usage.json"
    usage_path.write_text(json.dumps({
        "day": NOW.date().isoformat(),
        "month": NOW.strftime("%Y-%m"),
        "daily_datapoints": 0,
        "monthly_datapoints": 0,
        "secondary_rotation_index": 0,
    }))
    report = sync_core_set(sync_fn=fake_sync, now=NOW, usage_path=usage_path)
    assert [call.get("sport_id") for call in calls[:5]] == [4, 6, 38, 39, 13]
    assert calls[5]["run_number"] == CORE_ROTATION_COUNT
    assert calls[5]["market_ids"] == ["1", "2", "3"]
    assert calls[5]["max_events"] == 2
    assert calls[5]["usage_path"] == usage_path
    assert report["secondary_sport_id"] == 11
    assert report["secondary_competition_id"] == "eng_premier_league"
    assert report["secondary_rotation_index_before"] == 0
    assert report["secondary_rotation_index_after"] == 1
    assert json.loads(usage_path.read_text())["secondary_rotation_index"] == 1
    assert report["status"] == "ingested"
    assert report["sport_ids"] == [4, 6, 38, 39, 13, 11]
    assert report["sport"] == "basketball,football,ice_hockey,tennis"
    assert report["competitions_considered"] == 6
    assert report["registered_competitions_available"] == len(SPORT_ROTATION)
    assert report["competition"] == "NBA,NHL,ATP Tour,WTA Tour,Bundesliga,Premier League"
    assert report["events_received"] == 7
    assert report["quotes_received"] == 42
    assert report["data_points_billed"] == 54
    assert report["market_ids_used"] == ["1", "2", "3"]
    assert report["sports_considered"] == 4
    assert report["core_snapshot_count"] == 5
    assert len(report["snapshots"]) == 6
    assert report["daily_budget"] == 20_000
    assert report["monthly_budget"] == 200_000
    assert report["booking_code_attempts"] == 0
    assert report["credits_consumed"] == 0



def test_sync_core_set_reports_quota_block_without_claiming_ingestion(tmp_path):
    calls = []

    def fake_sync(**kwargs):
        calls.append(kwargs)
        sport_id = kwargs.get("sport_id")
        if sport_id is None:
            sport_id = SPORT_ROTATION[kwargs["run_number"]][0]
        return {
            "status": "quota_budget_reached",
            "sport_id": sport_id,
            "sports_checked": 1,
            "requests_made": 2,
            "data_points_billed": 0,
            "estimated_datapoints": 36,
            "events_received": 0,
            "quotes_received": 0,
            "bookmakers_received": [],
            "market_ids_used": [],
            "daily_datapoints_before": 19_990,
            "monthly_datapoints_before": 199_990,
            "daily_budget": 20_000,
        }

    report = sync_core_set(sync_fn=fake_sync, now=NOW, usage_path=tmp_path / "usage.json")
    assert len(calls) == 6
    assert report["status"] == "quota_budget_reached"
    assert report["data_points_billed"] == 0
    assert report["quotes_received"] == 0
    assert report["credits_consumed"] == 0





def test_sync_fetches_only_one_upcoming_event_per_core_sport(tmp_path):
    connection = connect(":memory:")
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path.endswith("/sports/dates"):
            return httpx.Response(200, json=_sports_dates(4))
        if "/markets/" in request.url.path:
            return httpx.Response(200, json=_market_counts())
        if request.url.path.endswith("/sports/4/schedule"):
            return httpx.Response(200, json={"schedules": [
                {"event_id": "event-1", "date_event": "2026-12-16T16:00:00Z", "event_status": "STATUS_SCHEDULED"},
                {"event_id": "event-2", "date_event": "2026-12-16T17:00:00Z", "event_status": "STATUS_SCHEDULED"},
                {"event_id": "event-3", "date_event": "2026-12-16T18:00:00Z", "event_status": "STATUS_SCHEDULED"},
            ]})
        if request.url.path.endswith("/events/event-1"):
            payload = _payload()
            return httpx.Response(200, headers={"X-Data-Delay-Seconds": "300", "X-Datapoints": "14"}, json=payload)
        if request.url.path.endswith("/events/event-2"):
            payload = _payload()
            row = payload["events"][0]
            row["event_id"] = "event-2"
            row["event_date"] = "2026-12-16T17:00:00Z"
            row["teams"][0]["name"] = "Away Harbor"
            row["teams"][0]["mascot"] = "Sharks"
            row["teams"][1]["name"] = "Home Harbor"
            row["teams"][1]["mascot"] = "Waves"
            for market in row["markets"]:
                for participant in market["participants"]:
                    participant["name"] = participant["name"].replace("Home City Lions", "Home Harbor Waves").replace("Away City Wolves", "Away Harbor Sharks")
            return httpx.Response(200, headers={"X-Data-Delay-Seconds": "300", "X-Datapoints": "14"}, json=payload)
        raise AssertionError(f"Unexpected URL: {request.url}")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    usage_path = tmp_path / "usage.json"
    report = sync(
        connection=connection, api_key="secret", now=NOW,
        sport_id=4, market_ids=["1", "3"], max_events=1,
        client=client, usage_path=usage_path, sleep_fn=lambda _: None,
    )
    assert report["status"] == "ingested"
    assert report["event_ids"] == ["event-1"]
    assert report["events_received"] == 1
    assert report["quotes_received"] == 9
    assert report["data_points_billed"] == 14
    assert report["requests_made"] == 4
    assert [request.url.path.rsplit("/", 1)[-1] for request in calls[-1:]] == ["event-1"]
    usage = json.loads(usage_path.read_text())
    assert usage["daily_datapoints"] == 14
    assert usage["monthly_datapoints"] == 14
    assert usage["requests"] == 4
    client.close()
    connection.close()


def test_sync_adapts_event_batch_to_remaining_free_quota(tmp_path):
    connection = connect(":memory:")

    def handler(request):
        if request.url.path.endswith("/sports/dates"):
            return httpx.Response(200, json=_sports_dates(4))
        if "/markets/" in request.url.path:
            return httpx.Response(200, json=_market_counts())
        if request.url.path.endswith("/sports/4/schedule"):
            return httpx.Response(200, json={"schedules": [
                {"event_id": "event-1", "date_event": "2026-12-16T16:00:00Z", "event_status": "STATUS_SCHEDULED"},
                {"event_id": "event-2", "date_event": "2026-12-16T17:00:00Z", "event_status": "STATUS_SCHEDULED"},
                {"event_id": "event-3", "date_event": "2026-12-16T18:00:00Z", "event_status": "STATUS_SCHEDULED"},
            ]})
        assert request.url.path.endswith("/events/event-1")
        return httpx.Response(
            200,
            headers={"X-Data-Delay-Seconds": "300", "X-Datapoints": "14"},
            json=_payload(),
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    usage_path = tmp_path / "usage.json"
    usage_path.write_text(json.dumps({
        "day": NOW.date().isoformat(),
        "month": NOW.strftime("%Y-%m"),
        "daily_datapoints": 12_480,
        "monthly_datapoints": 0,
    }))
    report = sync(
        connection=connection, api_key="secret", now=NOW,
        sport_id=4, market_ids=["1", "3"], max_events=3,
        client=client, usage_path=usage_path, sleep_fn=lambda _: None,
    )
    assert report["status"] == "ingested"
    assert report["event_ids"] == ["event-1"]
    assert report["events_received"] == 1
    assert report["data_points_billed"] == 14
    usage = json.loads(usage_path.read_text())
    assert usage["daily_datapoints"] == 12_494
    assert usage["monthly_datapoints"] == 14
    client.close()
    connection.close()


def test_snapshot_capture_time_uses_free_plan_observation_not_last_price_change():
    payload = _payload()
    old_update = "2026-12-16T08:00:00Z"
    for market in payload["events"][0]["markets"]:
        for participant in market["participants"]:
            for line in participant["lines"]:
                for price in line["prices"].values():
                    price["updated_at"] = old_update
    available_at = NOW - timedelta(minutes=5)
    result = normalize_snapshot(
        payload, sport_id=4, sport="basketball", competition_id="nba",
        competition_name="NBA", fetched_at=available_at, now=NOW,
    )
    assert len(result["quotes"]) == 12
    assert all(row["captured_at"] == available_at.isoformat() for row in result["quotes"])


def test_sync_rejects_unconfirmed_paid_or_realtime_plan(tmp_path):
    connection = connect(":memory:")
    def handler(request):
        if request.url.path.endswith("/sports/dates"):
            return httpx.Response(200, json=_sports_dates(4))
        if "/markets/" in request.url.path:
            return httpx.Response(200, json=_market_counts())
        return httpx.Response(
            200,
            headers={"X-Data-Delay-Seconds": "0", "X-Datapoints": "42"},
            json=_payload(),
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    report = sync(
        connection=connection, api_key="secret", now=NOW,
        sport_id=4, client=client, usage_path=tmp_path / "usage.json",
        sleep_fn=lambda _: None,
    )
    assert report["status"] == "free_plan_delay_not_confirmed"
    assert report["data_delay_seconds"] == 0
    assert report["events_inserted"] == 0
    assert report["quotes_inserted"] == 0
    assert list_market_quotes(connection, RUNDOWN_EVENT_ID, include_payload=False) == []
    client.close()
    connection.close()



def test_nba_sync_uses_next_scheduled_season_variant_date():
    connection = connect(":memory:")
    chosen_date = datetime(2026, 12, 17, 1, 0, tzinfo=timezone.utc)
    later_date = datetime(2026, 12, 18, 1, 0, tzinfo=timezone.utc)
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path.endswith("/sports/dates"):
            return httpx.Response(200, json={
                "4": {"dates": [int(later_date.timestamp())]},
                "23": {"dates": [int(chosen_date.timestamp())]},
                "24": {"dates": []},
                "32": {"dates": []},
            })
        if "/markets/" in request.url.path:
            assert "/sports/23/markets/2026-12-17" in request.url.path
            return httpx.Response(200, json={"23": [
                {"id": 1, "event_count": 2, "open_event_count": 2},
                {"id": 2, "event_count": 2, "open_event_count": 2},
                {"id": 3, "event_count": 2, "open_event_count": 2},
            ]})
        assert "/sports/23/events/2026-12-17" in request.url.path
        return httpx.Response(
            200,
            headers={"X-Data-Delay-Seconds": "300", "X-Datapoints": "42"},
            json=_payload(),
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    report = sync(
        connection=connection, api_key="secret", now=NOW,
        sport_id=4, client=client, usage_path=":memory:", sleep_fn=lambda _: None,
    )
    assert report["status"] == "ingested"
    assert report["sport_id"] == 23
    assert report["base_sport_id"] == 4
    assert report["target_date"] == "2026-12-17"
    assert len(calls) == 3
    client.close()
    connection.close()


def test_secondary_rotation_pointer_survives_daily_usage_reset(tmp_path):
    from therundown_sync import _load_usage
    usage_path = tmp_path / "usage.json"
    usage_path.write_text(json.dumps({
        "day": "2026-12-18",
        "month": "2026-12",
        "daily_datapoints": 900,
        "monthly_datapoints": 8000,
        "secondary_rotation_index": 7,
    }))
    usage = _load_usage(str(usage_path), NOW)
    assert usage["daily_datapoints"] == 0
    assert usage["monthly_datapoints"] == 8000
    assert usage["secondary_rotation_index"] == 7


def test_secondary_rotation_advances_after_quota_block(tmp_path):
    calls = []
    def fake_sync(**kwargs):
        calls.append(kwargs)
        sport_id = kwargs.get("sport_id")
        if sport_id is None:
            sport_id = SPORT_ROTATION[kwargs["run_number"]][0]
        row = next(row for row in SPORT_ROTATION if row[0] == sport_id)
        return {
            "status": "quota_budget_reached" if "run_number" in kwargs else "ingested",
            "sport_id": sport_id, "sport": row[1], "competition": row[3],
            "sports_checked": 1, "requests_made": 1, "data_points_billed": 0,
            "estimated_datapoints": 24, "events_seen": 0, "events_received": 0,
            "events_inserted": 0, "quotes_received": 0, "quotes_inserted": 0,
            "rejected_quotes": 0, "bookmakers_received": [], "market_ids_used": [],
            "daily_datapoints_before": 0, "monthly_datapoints_before": 0,
            "daily_budget": 20000,
        }
    usage_path = tmp_path / "usage.json"
    usage_path.write_text(json.dumps({
        "day": NOW.date().isoformat(), "month": NOW.strftime("%Y-%m"),
        "daily_datapoints": 0, "monthly_datapoints": 0,
        "secondary_rotation_index": 3,
    }))
    report = sync_core_set(sync_fn=fake_sync, now=NOW, usage_path=usage_path)
    assert report["status"] == "partial_quota_budget"
    assert report["secondary_sport_id"] == SPORT_ROTATION[CORE_ROTATION_COUNT + 3][0]
    assert json.loads(usage_path.read_text())["secondary_rotation_index"] == 4


def test_production_core_refresh_only_runs_on_main_pushes():
    from pathlib import Path
    workflow = Path(".github/workflows/therundown-core-refresh.yml").read_text()
    push = workflow.split("  push:", 1)[1].split("\n\npermissions:", 1)[0]
    assert "branches: [main]" in push
    assert "rotating secondary league" in workflow


def test_market_subset_fallbacks_preserve_multiple_markets_without_forcing_football_1x2():
    from therundown_sync import _market_subsets
    assert _market_subsets("basketball", ["1", "2", "3"]) == [
        ["1", "2", "3"], ["1", "3"], ["1"]
    ]
    assert _market_subsets("football", ["1", "2", "3"]) == [
        ["1", "2", "3"], ["2", "3"], ["3"]
    ]
    assert _market_subsets("tennis", ["1", "2", "3"]) == [
        ["1", "2", "3"], ["1", "3"], ["1"]
    ]


def test_sync_retries_incomplete_winner_market_and_keeps_better_whole_snapshot(tmp_path):
    connection = connect(":memory:")
    calls = []
    first = _payload()
    away_prices = first["events"][0]["markets"][0]["participants"][1]["lines"][0]["prices"]
    away_prices.pop("19")

    def handler(request):
        calls.append(request)
        if request.url.path.endswith("/sports/dates"):
            return httpx.Response(200, json=_sports_dates(4))
        if "/markets/" in request.url.path:
            return httpx.Response(200, json=_market_counts())
        if request.url.path.endswith("/sports/4/schedule"):
            return httpx.Response(200, json={"schedules": [
                {"event_id": "event-1", "date_event": "2026-12-16T16:00:00Z", "event_status": "STATUS_SCHEDULED"},
            ]})
        if request.url.path.endswith("/events/event-1"):
            if len([item for item in calls if item.url.path.endswith("/events/event-1")]) == 1:
                return httpx.Response(
                    200, headers={"X-Data-Delay-Seconds": "300", "X-Datapoints": "11"},
                    json=first,
                )
            return httpx.Response(
                200, headers={"X-Data-Delay-Seconds": "300", "X-Datapoints": "13"},
                json=_payload(),
            )
        raise AssertionError(f"Unexpected URL: {request.url}")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    usage_path = tmp_path / "usage.json"
    report = sync(
        connection=connection, api_key="secret", now=NOW,
        sport_id=4, market_ids=["1", "2", "3"], max_events=1,
        client=client, usage_path=usage_path, sleep_fn=lambda _: None,
    )
    assert report["status"] == "ingested"
    assert report["snapshot_retries"] == 1
    assert report["snapshot_retry_improvements"] == 1
    assert report["snapshot_retry_skipped_quota"] == 0
    assert report["snapshot_retry_errors"] == 0
    assert report["requests_made"] == 5
    assert report["data_points_billed"] == 24
    assert report["quotes_received"] == 12
    usage = json.loads(usage_path.read_text())
    assert usage["daily_datapoints"] == 24
    assert usage["monthly_datapoints"] == 24
    rows = list_market_quotes(connection, RUNDOWN_EVENT_ID, include_payload=False)
    assert len(rows) == 12
    client.close()
    connection.close()
