from datetime import datetime, timezone

import espn_historical_backfill as backfill


NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)


def _score_event():
    return {
        "id": "espn-historical-1",
        "home_team": "Arsenal",
        "away_team": "Chelsea",
        "commence_time": "2026-12-12T15:00:00Z",
        "completed": True,
        "scores": [
            {"name": "Arsenal", "score": 2},
            {"name": "Chelsea", "score": 1},
        ],
    }


def test_historical_event_and_result_are_built_without_odds():
    pair = backfill._completed_records(
        _score_event(),
        competition_id="eng_premier_league",
        sport="football",
        observed_at=NOW.isoformat(),
        source_url="https://espn.example/scoreboard",
    )

    assert pair is not None
    event, result = pair
    assert event["status"] == "finished"
    assert event["provider"] == "espn_historical"
    assert event["source_observed_at"] == "2026-12-12T15:00:00+00:00"
    assert result["provider"] == "espn"
    assert result["score_a"] == 2
    assert result["score_b"] == 1
    assert result["outcome"] == "a"
    assert result["match_method"] == "canonical_event_id"
    assert "odds" not in event
    assert "odds" not in result


def test_historical_backfill_creates_known_events_before_ingesting_scores(monkeypatch):
    def fake_fetch_day(client, sport_key, day):
        if sport_key == "soccer_epl" and day.isoformat() == "2026-12-12":
            return [_score_event()], "https://espn.example/scoreboard", None
        return [], "https://espn.example/scoreboard", None

    monkeypatch.setattr(backfill, "_fetch_day", fake_fetch_day)

    class FakeResponse:
        def __init__(self, payload):
            self.payload = payload
        def raise_for_status(self):
            return None
        def json(self):
            return self.payload

    class FakeClient:
        def __init__(self):
            self.posts = []
        def get(self, url, **kwargs):
            return FakeResponse({})
        def post(self, url, **kwargs):
            self.posts.append((url, kwargs["json"]))
            count = len(kwargs["json"].get("events", kwargs["json"].get("results", [])))
            return FakeResponse({"inserted": count, "replayed": 0})

    client = FakeClient()
    report = backfill.backfill_history(
        api_url="https://sports-machine.example",
        token="test-token",
        days_back=7,
        now=NOW,
        client=client,
        pause_seconds=0,
    )

    assert report["status"] == "completed"
    assert report["odds_used"] is False
    assert report["results_prepared"] == 1
    assert report["events_inserted"] == 1
    assert report["results_inserted"] == 1
    assert [url.rsplit("/", 1)[-1] for url, _ in client.posts] == ["events", "results"]
    assert client.posts[1][1]["results"][0]["provider_event_id"] == "espn-historical-1"


def test_historical_backfill_rejects_unbounded_or_invalid_horizons():
    import pytest

    with pytest.raises(ValueError, match="between 1 and 365"):
        backfill.backfill_history(
            api_url="https://sports-machine.example",
            token="test-token",
            days_back=366,
            now=NOW,
            client=object(),
        )
