from datetime import datetime, timezone

import pytest

from espn_score_api import _scoreboard_events, fetch_espn_scores


def test_scoreboard_normalizes_completed_match_only():
    payload = {
        "events": [{
            "id": "123",
            "date": "2026-12-10T18:00:00Z",
            "status": {"type": {"state": "post", "completed": True}},
            "competitions": [{
                "competitors": [
                    {"homeAway": "home", "team": {"displayName": "Home FC"}, "score": "2"},
                    {"homeAway": "away", "team": {"displayName": "Away FC"}, "score": "1"},
                ]
            }],
        }]
    }
    event = _scoreboard_events(payload)[0]
    assert event["completed"] is True
    assert event["scores"] == [
        {"name": "Home FC", "score": 2},
        {"name": "Away FC", "score": 1},
    ]
    assert event["_score_provider"] == "espn"


def test_incomplete_or_live_score_is_not_marked_completed():
    payload = {
        "events": [{
            "id": "456",
            "status": {"type": {"state": "in", "completed": False}},
            "competitions": [{
                "competitors": [
                    {"homeAway": "home", "team": {"displayName": "Home"}, "score": "1"},
                    {"homeAway": "away", "team": {"displayName": "Away"}, "score": "0"},
                ]
            }],
        }]
    }
    event = _scoreboard_events(payload)[0]
    assert event["completed"] is False


class Response:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class Client:
    def __init__(self):
        self.calls = []

    def get(self, url, *, params, timeout):
        self.calls.append((url, params, timeout))
        return Response({"events": []})


def test_fetch_espn_scores_requests_each_recent_date_and_uses_mapped_league():
    client = Client()
    result = fetch_espn_scores(
        sport_key="icehockey_nhl",
        days_from=2,
        now=datetime(2026, 12, 11, 0, 0, tzinfo=timezone.utc),
        client=client,
    )
    assert result["provider"] == "espn"
    assert len(client.calls) == 3
    assert all("/hockey/nhl/scoreboard" in call[0] for call in client.calls)
    assert [call[1]["dates"] for call in client.calls] == [
        "20261209", "20261210", "20261211"
    ]




def test_settlement_fixture_name_match_allows_provider_prefixes():
    from settle_telegram_slips import _find_score_event

    match, error = _find_score_event(
        {
            "participant_a": "SK Sturm Graz",
            "participant_b": "AZ Alkmaar",
            "kickoff": "2026-12-10T17:45:00Z",
        },
        [{
            "home_team": "Sturm Graz",
            "away_team": "AZ Alkmaar",
            "commence_time": "2026-12-10T18:00:00Z",
            "completed": True,
        }],
    )
    assert error is None
    assert match is not None


def test_fetch_espn_scores_supports_seven_day_result_backfill():
    client = Client()
    result = fetch_espn_scores(
        sport_key="basketball_nba",
        days_from=7,
        now=datetime(2026, 12, 11, 0, 0, tzinfo=timezone.utc),
        client=client,
    )
    assert len(client.calls) == 8
    assert result["provider"] == "espn"


def test_fetch_espn_scores_rejects_backfill_horizons_over_seven_days():
    with pytest.raises(ValueError, match="between 1 and 7"):
        fetch_espn_scores(sport_key="basketball_nba", days_from=8)



def test_fetch_espn_scores_tries_alternate_league_slug_after_empty_primary():
    payload = {
        "events": [{
            "id": "euroleague-live-score-1",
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

    class AlternateClient:
        def __init__(self):
            self.calls = []
        def get(self, url, *, params, timeout):
            self.calls.append(url)
            if "/euroleague/" in url:
                return Response({"events": []})
            return Response(payload)

    client = AlternateClient()
    result = fetch_espn_scores(
        sport_key="basketball_euroleague",
        days_from=1,
        now=datetime(2026, 12, 13, 0, 0, tzinfo=timezone.utc),
        client=client,
    )
    assert result["completed_count"] == 2
    assert all("/euro-league/scoreboard" in call for call in client.calls[2:])
    assert len(client.calls) == 4
