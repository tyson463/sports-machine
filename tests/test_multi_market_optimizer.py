import pytest

from multi_market_optimizer import generate_slip_proposals


def candidate(cid, event, probability=0.7, odds=1.8, eligible=True):
    return {
        "candidate_id": cid,
        "event_id": event,
        "odds": odds,
        "model_probability": probability,
        "eligibility_status": "eligible" if eligible else "excluded",
    }


def test_both_mode_returns_combine_and_distribute_proposals():
    result = generate_slip_proposals(
        [candidate("a", "e1"), candidate("b", "e2"), candidate("c", "e3")],
        {"mode": "both", "slip_count": 2, "min_legs": 2, "max_legs": 2},
    )
    assert set(result["proposals"]) == {"combine", "distribute"}
    assert result["approval_required"] is True
    assert result["automated_bet_placement"] is False


def test_same_event_multi_market_is_not_combined():
    result = generate_slip_proposals(
        [candidate("a", "e1"), candidate("b", "e1"), candidate("c", "e2")],
        {"mode": "combine", "slip_count": 3, "min_legs": 2, "max_legs": 3},
    )
    slips = result["proposals"]["combine"]["slips"]
    assert all(len(set(slip["event_ids"])) == len(slip["event_ids"]) for slip in slips)
    assert all(slip["same_event_multi_market_enabled"] is False for slip in slips)


def test_excluded_candidates_are_not_used():
    result = generate_slip_proposals(
        [candidate("a", "e1", eligible=False), candidate("b", "e2"), candidate("c", "e3")],
        {"mode": "combine", "min_legs": 2, "max_legs": 2},
    )
    ids = result["proposals"]["combine"]["slips"][0]["candidate_ids"]
    assert "a" not in ids


def test_no_forced_slips_when_pool_is_too_small():
    result = generate_slip_proposals(
        [candidate("a", "e1")],
        {"mode": "both", "min_legs": 2, "max_legs": 3},
    )
    assert result["proposals"]["combine"]["status"] == "no_qualifying_slips"
    assert result["proposals"]["distribute"]["status"] == "no_qualifying_slips"


def test_probability_uses_explicit_cross_event_independence_assumption():
    result = generate_slip_proposals(
        [candidate("a", "e1", 0.5), candidate("b", "e2", 0.4)],
        {"mode": "combine", "min_legs": 2, "max_legs": 2},
    )
    slip = result["proposals"]["combine"]["slips"][0]
    assert slip["estimated_probability"] == pytest.approx(0.2)
    assert slip["probability_method"] == "cross_event_product_with_independence_assumption"


def test_invalid_same_event_objective_is_rejected():
    with pytest.raises(ValueError, match="same-event"):
        generate_slip_proposals(
            [candidate("a", "e1"), candidate("b", "e2")],
            {"mode": "combine", "max_selections_per_event": 2},
        )


def test_duplicate_candidate_ids_are_deduplicated():
    result = generate_slip_proposals(
        [candidate("a", "e1"), candidate("a", "e2"), candidate("b", "e3")],
        {"mode": "combine", "min_legs": 2, "max_legs": 2},
    )
    slip = result["proposals"]["combine"]["slips"][0]
    assert len(slip["candidate_ids"]) == len(set(slip["candidate_ids"]))


def test_optimizer_rejects_oversized_candidate_pool():
    candidates = [
        candidate(f"c{i}", f"e{i}")
        for i in range(501)
    ]
    with pytest.raises(ValueError, match="candidate pool exceeds"):
        generate_slip_proposals(
            candidates,
            {"mode": "combine", "min_legs": 2, "max_legs": 2},
        )


def test_optimizer_rejects_unbounded_objective_limits():
    with pytest.raises(ValueError, match="safety limit"):
        generate_slip_proposals(
            [candidate("a", "e1"), candidate("b", "e2")],
            {"mode": "combine", "slip_count": 101},
        )
    with pytest.raises(ValueError, match="safety limit"):
        generate_slip_proposals(
            [candidate("a", "e1"), candidate("b", "e2")],
            {"mode": "combine", "max_legs": 21},
        )
