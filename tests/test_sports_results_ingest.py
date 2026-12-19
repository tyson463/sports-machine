from datetime import datetime, timezone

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
    assert result["match_method"] == "team_pair_and_kickoff"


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
