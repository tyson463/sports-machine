import pytest

from sport_market_registry import (
    COMPETITIONS,
    PROVIDER_MAPPED_MARKETS,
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


def test_competition_readiness_reflects_configured_provider_mappings_without_claiming_validation():
    assert COMPETITIONS
    configured = [item for item in COMPETITIONS.values() if item["status"] == "configured"]
    planned = [item for item in COMPETITIONS.values() if item["status"] == "planned"]
    assert len(configured) == len(PROVIDER_MAPPED_MARKETS)
    assert configured and planned
    assert all(item["data_status"] == "provider_mapped" for item in configured)
    assert all(item["data_status"] == "not_connected" for item in planned)
    assert all(item["validation"] == "not_tested" for item in COMPETITIONS.values())
    assert get_competition("nba")["markets_enabled"] == ["moneyline"]
    assert get_competition("atp_tour")["status"] == "configured"
    assert get_competition("wta_tour")["status"] == "configured"
    assert get_competition("ncaaf")["status"] == "configured"
    assert get_competition("cfl")["status"] == "configured"
    assert get_competition("fifa_world_cup")["status"] == "configured"
    assert get_competition("mex_liga_mx")["status"] == "configured"
    assert get_competition("esp_copa_del_rey")["status"] == "configured"
    assert get_competition("grand_slams")["markets_enabled"] == ["match_winner"]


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
    assert get_competition("nba")["status"] == "configured"
    sport = get_sport("football")
    sport["markets"].append("made_up")
    assert "made_up" not in get_sport("football")["markets"]


def test_filter_by_sport_and_status():
    football = list_competitions(sport="football")
    assert football
    assert all(item["sport"] == "football" for item in football)
    assert len(list_competitions(status="planned")) + len(list_competitions(status="configured")) == len(COMPETITIONS)


def test_invalid_status_is_rejected():
    with pytest.raises(ValueError):
        list_competitions(status="profitable")


def test_unknown_ids_return_none():
    assert get_sport("not_a_real_sport") is None
    assert get_competition("unknown_league") is None
