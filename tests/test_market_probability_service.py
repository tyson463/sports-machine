import math

import pytest

from market_probability_service import (
    build_score_probability_grid,
    derive_football_market_probabilities,
)


def test_score_grid_is_normalized_and_reports_truncation():
    result = build_score_probability_grid(1.45, 1.10)
    assert sum(row["probability"] for row in result["scorelines"]) == pytest.approx(1.0)
    assert result["truncated_probability_mass"] >= 0
    assert result["model_status"] == "experimental_unvalidated"


def test_all_derived_markets_share_one_coherent_score_distribution():
    result = derive_football_market_probabilities(1.6, 0.9, total_lines=(0.5, 1.5, 2.0, 2.5, 3.5))
    markets = result["markets"]
    assert sum(markets["1x2"].values()) == pytest.approx(1.0)
    assert sum(markets["both_teams_to_score"].values()) == pytest.approx(1.0)
    assert markets["double_chance"]["home_or_draw"] == pytest.approx(
        markets["1x2"]["home"] + markets["1x2"]["draw"]
    )
    assert markets["match_totals"]["2.5"]["over"] + markets["match_totals"]["2.5"]["under"] == pytest.approx(1.0)
    assert markets["match_totals"]["2.0"]["push"] > 0
    assert markets["home_team_totals"]["1.5"]["over"] + markets["home_team_totals"]["1.5"]["under"] == pytest.approx(1.0)


def test_btts_is_derived_from_scorelines_not_independent_market_formula():
    result = derive_football_market_probabilities(1.4, 1.2)
    yes = result["markets"]["both_teams_to_score"]["yes"]
    assert yes == pytest.approx((1 - math.exp(-1.4)) * (1 - math.exp(-1.2)), abs=1e-8)


@pytest.mark.parametrize("home,away", [(0, 1), (-1, 1), (float("nan"), 1), (11, 1), (True, 1)])
def test_invalid_expected_goal_rates_are_rejected(home, away):
    with pytest.raises(ValueError):
        build_score_probability_grid(home, away)


def test_invalid_lines_are_rejected():
    with pytest.raises(ValueError, match="unique"):
        derive_football_market_probabilities(1.2, 1.1, total_lines=(1.5, 1.5))



def test_asian_handicap_quarter_line_splits_stake_and_tracks_half_loss():
    from market_probability_service import asian_handicap_settlement_probabilities

    grid = build_score_probability_grid(1.4, 1.2)
    result = asian_handicap_settlement_probabilities(grid["scorelines"], -0.25)

    assert result["half_loss"] > 0
    assert result["full_win"] > 0
    assert result["full_loss"] > 0
    assert sum(result.values()) == pytest.approx(1.0)


def test_asian_handicap_plus_quarter_line_tracks_half_win():
    from market_probability_service import asian_handicap_settlement_probabilities

    grid = build_score_probability_grid(1.4, 1.2)
    result = asian_handicap_settlement_probabilities(grid["scorelines"], 0.25)

    assert result["half_win"] > 0
    assert sum(result.values()) == pytest.approx(1.0)


def test_derived_market_output_includes_asian_handicap_settlement():
    result = derive_football_market_probabilities(
        1.5, 1.1, asian_handicap_lines=(-0.25, 0.5, 1.0)
    )
    markets = result["markets"]["asian_handicap_home"]
    assert set(markets) == {"-0.25", "0.5", "1.0"}
    assert sum(markets["-0.25"].values()) == pytest.approx(1.0)
    assert markets["1.0"]["push"] > 0


@pytest.mark.parametrize("line", [0.1, -0.1, 12.25, float("nan"), True])
def test_invalid_asian_handicap_lines_are_rejected(line):
    with pytest.raises(ValueError):
        derive_football_market_probabilities(
            1.2, 1.1, asian_handicap_lines=(line,)
        )
