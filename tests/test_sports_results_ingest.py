from datetime import datetime, timezone

import pytest

from event_identity import canonical_event_id
from sports_results_ingest import (
    build_result_observation,
    collect_result_observations,
    match_score_event,
)


NOW = datetime(2026, 12, 19, 3, 0, tzinfo=timezone.utc)


def _local_event(*, event_id=None, participant_a="ATL Hawks", participant_b="ORL Magic"):
    start = "2026-12-19T00:10:00+00:00"
    event_id = event_id or canonical_event_id(
        "basketball", "nba", participant_a, participant_b, start,
    )
    return {
        "event_id": event_id,
        "competition_id": "nba",
        "sport": "basketball",
        "provider": "moviodds",
        "observed_at": "2026-12-18T23:00:00+00:00",
        "event": {
            "event_id": event_id,
            "competition_id": "nba",
            "sport": "basketball",
            "participant_a": participant_a,
            "participant_b": participant_b,
            "start_time": start,
            "status": "scheduled",
        },
    }


def _score_event():
    return {
        "id": "espn-123",
        "home_team": "Atlanta Hawks",
        "away_team": "Orlando Magic",
        "commence_time": "2026-12-19T00:10:00Z",
        "completed": True,
        "scores": [
            {"name": "Atlanta Hawks", "score": 110},
            {"name": "Orlando Magic", "score": 100},
        ],
    }


def test_espn_score_match_uses_canonical_id_and_provider_aliases():
    local = _local_event()
    matched = match_score_event(_score_event(), [local], "nba", "basketball")
    assert matched is not None
    assert matched[0]["event_id"] == local["event_id"]
    assert matched[1] == "canonical_event_id"


def test_result_observation_orients_scores_to_local_participant_order():
    local = _local_event(participant_a="ORL Magic", participant_b="ATL Hawks")
    matched = match_score_event(_score_event(), [local], "nba", "basketball")
    assert matched is not None
    result = build_result_observation(
        _score_event(), *matched[:2], *matched[2:],
        sport_key="basketball_nba",
        source_url="https://espn.example/scoreboard",
        observed_at=NOW.isoformat(),
    )
    assert result["score_a"] == 100
    assert result["score_b"] == 110
    assert result["outcome"] == "b"
    assert result["match_method"] == "canonical_event_id"


def test_result_matching_rejects_ambiguous_or_unfinished_events():
    local = _local_event(event_id="manual-event-1")
    duplicate = _local_event(event_id="manual-event-2")
    assert match_score_event(_score_event(), [local, duplicate], "nba", "basketball") is None
    unfinished = dict(_score_event(), completed=False)
    assert match_score_event(unfinished, [local], "nba", "basketball") is None


def test_collect_result_observations_only_returns_completed_matched_scores():
    local = _local_event()
    def fake_fetcher(*, sport_key, days_from, now, client):
        assert sport_key == "basketball_nba"
        assert days_from == 3
        return {
            "source_url": "https://espn.example/scoreboard",
            "fetched_at": now.isoformat(),
            "events": [_score_event(), dict(_score_event(), id="unmatched", home_team="Unknown Team")],
        }

    results, report = collect_result_observations(
        [local], days_back=3, now=NOW, score_fetcher=fake_fetcher,
    )
    assert len(results) == 1
    assert results[0]["event_id"] == local["event_id"]
    assert results[0]["score_a"] == 110
    assert report["completed_score_events"] == 2
    assert report["matched_results"] == 1
    assert report["unmatched_completed"] == 1
    assert report["unmatched_by_reason"]["no_local_team_pair"] == 1
    assert report["unmatched_samples"][0]["reason"] == "no_local_team_pair"


def test_result_ingest_posts_matched_scores_to_authenticated_api():
    from sports_results_ingest import ingest_results

    local = _local_event()
    class FakeResponse:
        status_code = 200
        def __init__(self, payload):
            self.payload = payload
        def raise_for_status(self):
            return None
        def json(self):
            return self.payload

    class FakeClient:
        def __init__(self):
            self.posts = []
            self.headers = []
        def get(self, url, **kwargs):
            self.headers.append(kwargs.get("headers"))
            return FakeResponse({"events": [local]})
        def post(self, url, **kwargs):
            self.posts.append(kwargs["json"])
            self.headers.append(kwargs.get("headers"))
            return FakeResponse({"inserted": 1, "replayed": 0})

    def fake_fetcher(**kwargs):
        return {
            "source_url": "https://espn.example/scoreboard",
            "fetched_at": NOW.isoformat(),
            "events": [_score_event()],
        }

    client = FakeClient()
    report = ingest_results(
        api_url="https://sports-machine.example",
        token="test-token",
        days_back=3,
        now=NOW,
        client=client,
        score_fetcher=fake_fetcher,
    )
    assert report["status"] == "completed"
    assert report["results_prepared"] == 1
    assert report["results_inserted"] == 1
    assert client.posts[0]["results"][0]["provider"] == "espn"
    assert all(item["Authorization"] == "Bearer test-token" for item in client.headers)


def test_result_ingest_workflow_runs_periodically_after_main_image_build():
    from pathlib import Path
    workflow = Path(".github/workflows/sports-results-ingest.yml").read_text()
    assert 'cron: "25 */6 * * *"' in workflow
    assert "Build and publish Sports Machine container" in workflow
    assert "branches: [main]" in workflow
    assert "sports_results_ingest.py" in workflow
    assert "sports-machine-result-ingest" in workflow


def test_result_collection_rejects_backfill_horizons_over_seven_days():
    from sports_results_ingest import collect_result_observations
    with pytest.raises(ValueError, match="between 1 and 7"):
        collect_result_observations([], days_back=8, now=NOW)


def test_result_ingest_retries_legacy_validation_response_during_api_rollout(monkeypatch):
    from sports_results_ingest import ingest_results
    monkeypatch.setattr("sports_results_ingest.time.sleep", lambda _seconds: None)

    class FakeResponse:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self.payload = payload
        def raise_for_status(self):
            return None
        def json(self):
            return self.payload

    class FakeClient:
        def __init__(self):
            self.calls = 0
        def get(self, url, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return FakeResponse(422, {"detail": "days_back must be between 1 and 3"})
            return FakeResponse(200, {"events": []})

    client = FakeClient()
    report = ingest_results(
        api_url="https://sports-machine.example",
        token="test-token",
        days_back=7,
        now=NOW,
        client=client,
        score_fetcher=lambda **kwargs: {"events": [], "source_url": "", "fetched_at": NOW.isoformat()},
    )
    assert client.calls == 2
    assert report["status"] == "completed"
    assert report["candidate_events"] == 0


def test_reversed_canonical_id_wins_over_duplicate_provider_event_id():
    canonical_local = _local_event(
        participant_a="ORL Magic", participant_b="ATL Hawks",
    )
    duplicate_provider_event = dict(canonical_local)
    duplicate_provider_event["event_id"] = "sportybet:sr:match:72221484"

    matched = match_score_event(
        _score_event(),
        [duplicate_provider_event, canonical_local],
        "nba",
        "basketball",
    )
    assert matched is not None
    assert matched[0]["event_id"] == canonical_local["event_id"]
    assert matched[1] == "canonical_event_id"


def test_result_matching_collapses_repeated_provider_observations_of_same_fixture():
    local = _local_event(event_id="canonical-same-fixture")
    duplicate_observation = dict(local)
    duplicate_observation["provider"] = "second-bookmaker"
    duplicate_observation["observed_at"] = "2026-12-19T02:00:00+00:00"

    matched = match_score_event(
        _score_event(),
        [local, duplicate_observation],
        "nba",
        "basketball",
    )

    assert matched is not None
    assert matched[0]["event_id"] == "canonical-same-fixture"
    assert matched[1] == "team_pair_and_kickoff"



def test_result_ingest_retries_idempotent_post_after_read_timeout(monkeypatch):
    import httpx
    from sports_results_ingest import ingest_results

    monkeypatch.setattr("sports_results_ingest.time.sleep", lambda _seconds: None)
    local = _local_event()

    class FakeResponse:
        status_code = 200
        def raise_for_status(self):
            return None
        def json(self):
            return {"inserted": 1, "replayed": 0}

    class FakeClient:
        def __init__(self):
            self.post_calls = 0
        def get(self, url, **kwargs):
            return type("Response", (), {
                "status_code": 200,
                "raise_for_status": lambda self: None,
                "json": lambda self: {"events": [local]},
            })()
        def post(self, url, **kwargs):
            self.post_calls += 1
            if self.post_calls == 1:
                raise httpx.ReadTimeout("simulated response timeout")
            return FakeResponse()

    client = FakeClient()
    report = ingest_results(
        api_url="https://sports-machine.example",
        token="test-token",
        days_back=3,
        now=NOW,
        client=client,
        score_fetcher=lambda **kwargs: {
            "source_url": "https://espn.example/scoreboard",
            "fetched_at": NOW.isoformat(),
            "events": [_score_event()],
        },
    )

    assert client.post_calls == 2
    assert report["status"] == "completed"
    assert report["results_prepared"] == 1
    assert report["results_inserted"] == 1
