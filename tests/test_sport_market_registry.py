import pytest

from sport_market_registry import (
    COMPETITIONS,
    STATUSES,
    coverage_report,
    get_competition,
    get_sport,
    list_competitions,
)


def test_registry_contains_multiple_sports_and_competitions():
    report = coverage_report()
    assert report["sports_registered"] >= 14
    assert report["competitions_registered"] >= 25
    assert {"football", "basketball", "tennis", "baseball", "ice_hockey", "american_football", "cricket", "rugby_league", "rugby_union", "handball", "aussie_rules", "lacrosse", "mma", "boxing"} <= set(report["by_sport"])


def test_competitions_are_not_misrepresented_as_live_or_validated():
    assert COMPETITIONS
    assert all(item["status"] == "planned" for item in COMPETITIONS.values())
    assert all(item["data_status"] == "not_connected" for item in COMPETITIONS.values())
    assert all(item["validation"] == "not_tested" for item in COMPETITIONS.values())


def test_sport_market_catalogues_are_sport_specific():
    football = get_sport("football")
    basketball = get_sport("basketball")
    tennis = get_sport("tennis")
    assert "both_teams_to_score" in football["markets"]
    assert "spread" in basketball["markets"]
    assert "total_games" in tennis["markets"]
    assert "both_teams_to_score" not in basketball["markets"]


def test_getters_return_copies():
    item = get_competition("nba")
    item["status"] = "live"
    assert get_competition("nba")["status"] == "planned"
    sport = get_sport("football")
    sport["markets"].append("made_up")
    assert "made_up" not in get_sport("football")["markets"]


def test_filter_by_sport_and_status():
    football = list_competitions(sport="football")
    assert football
    assert all(item["sport"] == "football" for item in football)
    assert len(list_competitions(status="planned")) == len(COMPETITIONS)


def test_invalid_status_is_rejected():
    with pytest.raises(ValueError):
        list_competitions(status="profitable")


def test_unknown_ids_return_none():
    assert get_sport("not_a_real_sport") is None
    assert get_competition("unknown_league") is None
