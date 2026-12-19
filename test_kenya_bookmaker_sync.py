from datetime import datetime, timezone
from unittest.mock import patch

from event_identity import canonical_event_id
from kenya_bookmaker_sync import _betpawa_1x2, _sportybet_1x2, build_batch


def test_canonical_event_id_joins_provider_team_name_variants():
    first = canonical_event_id(
        "football", "eng_premier_league", "Fulham", "Brentford",
        "2026-12-12T15:00:00Z",
    )
    second = canonical_event_id(
        "football", "eng_premier_league", "Fulham FC", "Brentford FC",
        "2026-12-12T15:10:00+00:00",
    )
    assert first == second


def test_canonical_event_id_keeps_competitions_and_distinct_kickoff_buckets_separate():
    base = canonical_event_id(
        "football", "eng_premier_league", "Fulham", "Brentford",
        "2026-12-12T15:00:00Z",
    )
    other_competition = canonical_event_id(
        "football", "eng_championship", "Fulham", "Brentford",
        "2026-12-12T15:00:00Z",
    )
    other_time = canonical_event_id(
        "football", "eng_premier_league", "Fulham", "Brentford",
        "2026-12-12T17:00:00Z",
    )
    assert base != other_competition
    assert base != other_time


def test_sportybet_mainline_normalizes_home_draw_away():
    quotes = _sportybet_1x2({
        "markets": [{
            "id": "1", "desc": "1X2", "status": "0",
            "outcomes": [
                {"id": "1", "desc": "Home", "odds": "3.10"},
                {"id": "2", "desc": "Draw", "odds": "3.60"},
                {"id": "3", "desc": "Away", "odds": "2.35"},
            ],
        }]
    }, "Fulham", "Brentford")
    assert [(q["selection"], q["odds"]) for q in quotes] == [
        ("Fulham", 3.10), ("Draw", 3.60), ("Brentford", 2.35)
    ]


def test_betpawa_mainline_excludes_up_and_half_time_variants():
    quotes = _betpawa_1x2({
        "markets": [
            {"marketType": {"displayName": "1X2 1UP | Full Time"},
             "row": [{"prices": [{"name": "1", "odds": 1.8}]}]},
            {"marketType": {"displayName": "1X2 | First Half"},
             "row": [{"prices": [{"name": "1", "odds": 1.9}]}]},
            {"marketType": {"displayName": "1X2 | Full Time"},
             "row": [{"prices": [
                 {"name": "1", "odds": 3.09},
                 {"name": "X", "odds": 3.60},
                 {"name": "2", "odds": 2.38},
             ]}]},
        ]
    }, "Fulham", "Brentford")
    assert [(q["selection"], q["odds"]) for q in quotes] == [
        ("Fulham", 3.09), ("Draw", 3.60), ("Brentford", 2.38)
    ]


def test_build_batch_joins_both_bookmakers_for_one_fixture():
    kickoff_ms = 1797087600000
    sporty_event = {
        "eventId": "sr:match:72221484",
        "homeTeamName": "Fulham",
        "awayTeamName": "Brentford",
        "estimateStartTime": kickoff_ms,
        "sport": {
            "id": "sr:sport:1", "name": "Football",
            "category": {
                "id": "sr:category:1", "name": "England",
                "tournament": {"id": "sr:tournament:17", "name": "Premier League"},
            },
        },
        "markets": [
            {"id": "1", "desc": "1X2", "status": "0", "outcomes": [
                {"id": "1", "desc": "Home", "odds": "3.10"},
                {"id": "2", "desc": "Draw", "odds": "3.60"},
                {"id": "3", "desc": "Away", "odds": "2.35"},
            ]},
            {"id": "totals", "desc": "Total Goals Over/Under", "status": "0", "outcomes": [
                {"desc": "Over 2.5", "odds": "1.85"},
                {"desc": "Under 2.5", "odds": "1.95"},
            ]},
            {"id": "btts", "desc": "Both Teams to Score", "status": "0", "outcomes": [
                {"desc": "Yes", "odds": "1.75"},
                {"desc": "No", "odds": "2.05"},
            ]},
        ],
    }
    sporty_payload = {
        "data": {
            "tournaments": [{
                "id": "sr:tournament:17", "name": "Premier League",
                "categoryName": "England", "events": [sporty_event],
            }]
        }
    }
    betpawa_detail = {
        "markets": [
            {"marketType": {"displayName": "1X2 | Full Time"},
             "row": [{"prices": [
                 {"name": "1", "odds": 3.09},
                 {"name": "X", "odds": 3.60},
                 {"name": "2", "odds": 2.38},
             ]}]},
            {"marketType": {"displayName": "Total Goals"},
             "row": [{"prices": [
                 {"name": "Over 2.5", "odds": 1.90},
                 {"name": "Under 2.5", "odds": 1.90},
             ]}]},
            {"marketType": {"displayName": "Both Teams to Score"},
             "row": [{"prices": [
                 {"name": "Yes", "odds": 1.80},
                 {"name": "No", "odds": 2.00},
             ]}]},
        ]
    }
    now = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)
    with patch("kenya_bookmaker_sync._fixtures", return_value=sporty_payload), \
         patch("kenya_bookmaker_sync._search_events", return_value={"id": 39687079}), \
         patch("kenya_bookmaker_sync.betpawa_request", return_value=betpawa_detail), \
         patch("kenya_bookmaker_sync.time.sleep"):
        batch = build_batch(now=now, max_fixtures=1, pause_seconds=0)

    assert batch["report"]["two_bookmaker_fixtures"] == 1
    assert len(batch["events"]) == 2
    assert len(batch["quotes"]) == 14
    assert len({event["event_id"] for event in batch["events"]}) == 1
    assert {quote["bookmaker"] for quote in batch["quotes"]} == {
        "SportyBet Kenya", "BetPawa Kenya"
    }
    assert {quote["market"] for quote in batch["quotes"]} == {
        "1x2", "totals", "both_teams_to_score"
    }
    assert batch["report"]["markets_prepared"] == [
        "1x2", "both_teams_to_score", "totals"
    ]


def test_default_kenya_fixture_cap_covers_current_provider_feed():
    from kenya_bookmaker_sync import MAX_FIXTURES
    assert MAX_FIXTURES >= 36


def test_scheduled_kenya_sync_uses_expanded_fixture_cap():
    from pathlib import Path
    workflow = Path(".github/workflows/kenya-bookmaker-market-sync.yml").read_text()
    assert 'KENYA_BOOKMAKER_MAX_FIXTURES: "40"' in workflow
