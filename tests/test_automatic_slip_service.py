from datetime import datetime, timedelta, timezone

import pytest

from sports_market_store import connect, record_event, record_market_quote
from automatic_slip_service import build_automatic_football_slips


def _seed_event(connection, now, event_id, home, away, *, odds=(1.6, 3.8, 5.5), books=("book_a", "book_b", "book_c"), age_minutes=0):
    observed = (now - timedelta(minutes=age_minutes)).isoformat()
    kickoff = (now + timedelta(hours=6)).isoformat()
    record_event(connection, {
        "event_id": event_id,
        "competition_id": "eng_premier_league",
        "sport": "football",
        "start_time": kickoff,
        "home_or_player_a": home,
        "away_or_player_b": away,
        "status": "scheduled",
        "provider": "the_odds_api",
        "source_observed_at": observed,
    })
    for bookmaker in books:
        for selection, price in zip((home, "Draw", away), odds):
            record_market_quote(connection, {
                "event_id": event_id,
                "competition_id": "eng_premier_league",
                "sport": "football",
                "market": "1x2",
                "selection": selection,
                "odds": price,
                "provider": "the_odds_api",
                "bookmaker": bookmaker,
                "captured_at": observed,
            })


@pytest.fixture
def database():
    connection = connect(":memory:")
    yield connection
    connection.close()


def test_automatically_builds_slips_from_fresh_multi_bookmaker_data(database):
    now = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
    _seed_event(database, now, "event_1", "Home One", "Away One")
    _seed_event(database, now, "event_2", "Home Two", "Away Two")

    result = build_automatic_football_slips(database, now=now)

    assert result["status"] == "proposed"
    assert result["candidate_count"] == 2
    assert result["eligible_slip_count"] == 1
    slip = result["slips"][0]
    assert slip["leg_count"] == 2
    assert slip["combined_odds"] == pytest.approx(2.56)
    assert slip["automated_bet_placement"] is False
    assert slip["approval_required"] is True
    assert all(leg["bookmaker_count"] == 3 for leg in slip["legs"])
    assert slip["risk_level"] == "caution"
    assert "Two selections from the same competition" in slip["risk_flags"]



def test_configured_two_bookmaker_threshold_is_respected(database):
    now = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
    _seed_event(database, now, "event_1", "Home One", "Away One", books=("book_a", "book_b"))
    _seed_event(database, now, "event_2", "Home Two", "Away Two", books=("book_a", "book_b"))

    result = build_automatic_football_slips(database, now=now, min_bookmakers=2)

    assert result["candidate_count"] == 2
    assert result["eligible_slip_count"] == 1
    assert all(leg["bookmaker_count"] == 2 for leg in result["slips"][0]["legs"])
    assert result["filters"]["minimum_bookmakers_per_event"] == 2


def test_no_slips_when_bookmaker_coverage_is_insufficient(database):
    now = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
    _seed_event(database, now, "event_1", "Home One", "Away One", books=("only_book",))
    _seed_event(database, now, "event_2", "Home Two", "Away Two", books=("only_book",))

    result = build_automatic_football_slips(database, now=now)

    assert result["status"] == "no_qualifying_slips"
    assert result["candidate_count"] == 0
    assert result["slips"] == []


def test_stale_quotes_are_excluded(database):
    now = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
    _seed_event(database, now, "event_1", "Home One", "Away One", age_minutes=500)
    _seed_event(database, now, "event_2", "Home Two", "Away Two", age_minutes=500)

    result = build_automatic_football_slips(database, now=now)

    assert result["candidate_count"] == 0
    assert result["slips"] == []


def test_finished_and_out_of_horizon_events_are_excluded(database):
    now = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
    for event_id, home, away, kickoff in (
        ("finished", "Home A", "Away A", (now - timedelta(hours=1)).isoformat()),
        ("far_future", "Home B", "Away B", (now + timedelta(days=4)).isoformat()),
    ):
        record_event(database, {
            "event_id": event_id,
            "competition_id": "eng_premier_league",
            "sport": "football",
            "start_time": kickoff,
            "home_or_player_a": home,
            "away_or_player_b": away,
            "status": "scheduled",
            "provider": "the_odds_api",
            "source_observed_at": now.isoformat(),
        })
        for bookmaker in ("book_a", "book_b", "book_c"):
            for selection, price in zip((home, "Draw", away), (1.6, 3.8, 5.5)):
                record_market_quote(database, {
                    "event_id": event_id,
                    "competition_id": "eng_premier_league",
                    "sport": "football",
                    "market": "1x2",
                    "selection": selection,
                    "odds": price,
                    "provider": "the_odds_api",
                    "bookmaker": bookmaker,
                    "captured_at": now.isoformat(),
                })

    result = build_automatic_football_slips(database, now=now)

    assert result["candidate_count"] == 0
    assert result["slips"] == []


def test_invalid_configuration_is_rejected(database):
    with pytest.raises(ValueError, match="min_bookmakers"):
        build_automatic_football_slips(
            database,
            now=datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc),
            min_bookmakers=1,
        )



def test_ukrainian_clubs_are_excluded(database):
    now = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
    _seed_event(database, now, "ukraine_event", "Slovan Bratislava", "Shakhtar Donetsk")
    _seed_event(database, now, "normal_event", "Home One", "Away One")

    result = build_automatic_football_slips(database, now=now)

    assert result["candidate_count"] == 1
    assert all(
        "shakhtar" not in leg["home_team"].lower()
        and "shakhtar" not in leg["away_team"].lower()
        for candidate in result["candidate_pool"]
        for leg in [candidate]
    )


def test_generated_slips_do_not_repeat_fixtures_across_slips(database):
    now = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
    for index in range(6):
        _seed_event(database, now, f"event_{index}", f"Home {index}", f"Away {index}")

    result = build_automatic_football_slips(database, now=now)
    event_ids = [
        leg["event_id"]
        for slip in result["slips"]
        for leg in slip["legs"]
    ]

    assert len(event_ids) == len(set(event_ids))
    assert result["filters"]["unique_fixtures_across_slips"] is True



def test_builder_rejects_three_or_more_legs_from_one_competition(database):
    now = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
    for index in range(4):
        _seed_event(
            database, now, f"same_comp_{index}",
            f"Home {index}", f"Away {index}",
            odds=(1.3, 4.0, 6.0),
        )

    result = build_automatic_football_slips(database, now=now)

    assert result["candidate_count"] == 4
    assert result["eligible_slip_count"] == 0
    assert result["slips"] == []
    assert result["filters"]["maximum_legs_per_competition"] == 2
    assert result["filters"]["rejected_for_competition_concentration"] > 0
