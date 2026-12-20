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



def test_historical_backfill_can_target_one_competition(monkeypatch):
    seen = []
    monkeypatch.setattr(
        backfill, "_fetch_day",
        lambda client, sport_key, day: (seen.append(sport_key) or [], "", None),
    )

    class FakeResponse:
        status_code = 200
        def raise_for_status(self):
            return None
        def json(self):
            return {}

    class FakeClient:
        def get(self, url, **kwargs):
            return FakeResponse()

    report = backfill.backfill_history(
        api_url="https://sports-machine.example",
        token="test-token",
        days_back=1,
        competition_filter="euroleague",
        now=NOW,
        client=FakeClient(),
        pause_seconds=0,
    )
    assert report["competition_filter"] == "euroleague"
    assert report["competitions_checked"] == 1
    assert report["scoreboard_requests"] == 2
    assert seen == ["basketball_euroleague", "basketball_euroleague"]


def test_historical_backfill_rejects_unknown_competition_filter():
    import pytest
    with pytest.raises(ValueError, match="mapped ESPN competition_id"):
        backfill.backfill_history(
            api_url="https://sports-machine.example",
            token="test-token",
            days_back=1,
            competition_filter="not-a-real-league",
            now=NOW,
            client=object(),
        )


def test_historical_fetch_tries_alternate_slug_after_empty_primary():
    from datetime import date

    payload = {
        "events": [{
            "id": "euroleague-event-1",
            "date": "2026-12-12T18:00:00Z",
            "status": {"type": {"state": "post", "completed": True}},
            "competitions": [{
                "competitors": [
                    {"homeAway": "home", "team": {"displayName": "Olympiacos"}, "score": "80"},
                    {"homeAway": "away", "team": {"displayName": "Real Madrid"}, "score": "77"},
                ]
            }],
        }]
    }

    class FakeResponse:
        status_code = 200
        def __init__(self, body):
            self.body = body
        def raise_for_status(self):
            return None
        def json(self):
            return self.body

    class FakeClient:
        def __init__(self):
            self.calls = []
        def get(self, url, **kwargs):
            self.calls.append(url)
            if "/euroleague/" in url:
                return FakeResponse({"events": []})
            return FakeResponse(payload)

    client = FakeClient()
    events, source_url, error = backfill._fetch_day(
        client, "basketball_euroleague", date(2026, 12, 12)
    )
    assert error is None
    assert len(events) == 1
    assert source_url.endswith("/basketball/euro-league/scoreboard")
    assert len(client.calls) == 2



def test_historical_backfill_skips_participants_that_cannot_form_a_canonical_identity():
    malformed = _score_event()
    malformed["home_team"] = "FC"
    assert backfill._completed_records(
        malformed,
        competition_id="eng_premier_league",
        sport="football",
        observed_at=NOW.isoformat(),
        source_url="https://espn.example/scoreboard",
    ) is None

    duplicate = _score_event()
    duplicate["home_team"] = "FC Arsenal"
    duplicate["away_team"] = "Arsenal FC"
    assert backfill._completed_records(
        duplicate,
        competition_id="eng_premier_league",
        sport="football",
        observed_at=NOW.isoformat(),
        source_url="https://espn.example/scoreboard",
    ) is None


def test_nhl_historical_backfill_normalizes_final_scores_and_maps_the_league():
    from datetime import date
    from espn_score_api import _scoreboard_events, ESPN_LEAGUES

    assert ESPN_LEAGUES["icehockey_nhl"] == [("hockey", "nhl")]
    payload = {
        "events": [{
            "id": "nhl-espn-2026-12-18",
            "date": "2026-12-18T00:00:00Z",
            "status": {"type": {"state": "post", "completed": True, "detail": "Final/OT"}},
            "competitions": [{
                "competitors": [
                    {"homeAway": "home", "team": {"displayName": "Boston Bruins"}, "score": "4"},
                    {"homeAway": "away", "team": {"displayName": "Montreal Canadiens"}, "score": "3"},
                ]
            }],
        }]
    }
    normalized = _scoreboard_events(payload)
    assert len(normalized) == 1
    assert normalized[0]["completed"] is True
    assert normalized[0]["scores"] == [
        {"name": "Boston Bruins", "score": 4},
        {"name": "Montreal Canadiens", "score": 3},
    ]

    pair = backfill._completed_records(
        normalized[0],
        competition_id="nhl",
        sport="ice_hockey",
        observed_at=NOW.isoformat(),
        source_url="https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/scoreboard",
    )
    assert pair is not None
    event, result = pair
    assert event["sport"] == "ice_hockey"
    assert result["sport"] == "ice_hockey"
    assert result["competition_id"] == "nhl"
    assert result["score_a"] == 4
    assert result["score_b"] == 3
    assert result["outcome"] == "a"
