import pytest

from market_dependency import analyze_market_dependencies


def pick(event, market, selection, point=None):
    return {
        "event_id": event,
        "market": market,
        "selection": selection,
        "point": point,
    }


def test_single_selection_per_event_does_not_require_joint_model():
    result = analyze_market_dependencies([
        pick("e1", "1x2", "home"),
        pick("e2", "totals", "over", 2.5),
    ])
    assert result["same_event_groups"] == []
    assert result["conflicts"] == []
    assert result["safe_to_multiply_marginals"] is False
    assert result["cross_event_dependence_status"] == "not_assessed"


def test_two_markets_from_same_event_are_flagged_for_joint_model():
    result = analyze_market_dependencies([
        pick("e1", "1x2", "home"),
        pick("e1", "totals", "over", 2.5),
    ])
    assert len(result["same_event_groups"]) == 1
    assert result["joint_probability_status"] == "not_estimated"
    assert result["safe_to_multiply_marginals"] is False


def test_opposite_total_outcomes_at_same_line_are_conflict():
    result = analyze_market_dependencies([
        pick("e1", "totals", "over", 2.5),
        pick("e1", "totals", "under", 2.5),
    ])
    assert result["conflicts"][0]["type"] == "mutually_exclusive_outcomes"


def test_duplicate_selection_is_reported():
    result = analyze_market_dependencies([
        pick("e1", "1x2", "home"),
        pick("e1", "1x2", "home"),
    ])
    assert result["conflicts"][0]["type"] == "duplicate_selection"


def test_different_total_lines_are_not_mistaken_for_opposites():
    result = analyze_market_dependencies([
        pick("e1", "totals", "over", 2.5),
        pick("e1", "totals", "under", 3.5),
    ])
    assert result["conflicts"] == []
    assert result["safe_to_multiply_marginals"] is False


def test_missing_event_or_market_is_rejected():
    with pytest.raises(ValueError, match="event_id"):
        analyze_market_dependencies([{"market": "1x2", "selection": "home"}])
    with pytest.raises(ValueError, match="market"):
        analyze_market_dependencies([{"event_id": "e1", "selection": "home"}])


def test_non_list_is_rejected():
    with pytest.raises(ValueError, match="list"):
        analyze_market_dependencies(None)


def test_three_way_home_and_draw_are_mutually_exclusive():
    result = analyze_market_dependencies([
        pick("e1", "1x2", "home"),
        pick("e1", "1x2", "draw"),
    ])
    assert result["conflicts"][0]["type"] == "mutually_exclusive_outcomes"


def test_multiple_different_events_are_not_certified_independent():
    result = analyze_market_dependencies([
        pick("e1", "1x2", "home"),
        pick("e2", "1x2", "away"),
    ])
    assert result["same_event_groups"] == []
    assert result["safe_to_multiply_marginals"] is False
    assert result["cross_event_dependence_status"] == "not_assessed"


def test_non_string_selection_fields_are_rejected():
    with pytest.raises(ValueError, match="string event_id"):
        analyze_market_dependencies([pick(None, "1x2", "home")])


def test_non_finite_line_point_is_rejected():
    with pytest.raises(ValueError, match="finite"):
        analyze_market_dependencies([pick("e1", "totals", "over", float("nan"))])
