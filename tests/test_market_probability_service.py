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
