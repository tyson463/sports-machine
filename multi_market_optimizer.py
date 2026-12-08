"""Conservative first-pass optimizer for eligible market candidates.

The initial optimizer permits at most one selection per event in each slip.
Cross-event probability products are explicitly labelled as an independence
assumption. Same-event multi-market combinations remain disabled until a
validated joint-probability model is integrated.
"""
from itertools import combinations
import math

MAX_CANDIDATES = 500
MAX_COMBINATION_EVALUATIONS = 100000
MAX_SLIP_COUNT = 100
MAX_LEGS = 20


def _validate_objective(objective):
    if not isinstance(objective, dict):
        raise ValueError("objective must be an object")
    mode = objective.get("mode", "both")
    if mode not in {"combine", "distribute", "both"}:
        raise ValueError("mode must be combine, distribute, or both")
    slip_count = objective.get("slip_count", 3)
    min_legs = objective.get("min_legs", 2)
    max_legs = objective.get("max_legs", 4)
    max_per_event = objective.get("max_selections_per_event", 1)
    max_uses = objective.get("max_candidate_uses", 2)
    for name, value in (
        ("slip_count", slip_count), ("min_legs", min_legs),
        ("max_legs", max_legs), ("max_selections_per_event", max_per_event),
        ("max_candidate_uses", max_uses),
    ):
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise ValueError(name + " must be a positive integer")
    if slip_count > MAX_SLIP_COUNT:
        raise ValueError("slip_count exceeds the safety limit")
    if max_legs > MAX_LEGS:
        raise ValueError("max_legs exceeds the safety limit")
    if max_uses > MAX_SLIP_COUNT:
        raise ValueError("max_candidate_uses exceeds the safety limit")
    if min_legs > max_legs:
        raise ValueError("min_legs cannot exceed max_legs")
    if max_per_event != 1:
        raise ValueError("same-event multi-market slips are disabled until joint modelling is validated")
    min_odds = objective.get("min_combined_odds")
    max_odds = objective.get("max_combined_odds")
    for name, value in (("min_combined_odds", min_odds), ("max_combined_odds", max_odds)):
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(float(value)) or float(value) <= 1
        ):
            raise ValueError(name + " must be a finite number greater than 1")
    if min_odds is not None and max_odds is not None and min_odds > max_odds:
        raise ValueError("min_combined_odds cannot exceed max_combined_odds")
    return {
        "mode": mode, "slip_count": slip_count, "min_legs": min_legs,
        "max_legs": max_legs, "max_selections_per_event": max_per_event,
        "max_candidate_uses": max_uses,
        "min_combined_odds": float(min_odds) if min_odds is not None else None,
        "max_combined_odds": float(max_odds) if max_odds is not None else None,
    }


def _prepare(candidates):
    if not isinstance(candidates, list):
        raise ValueError("candidates must be a list")
    eligible = []
    seen = set()
    for item in candidates:
        if not isinstance(item, dict):
            raise ValueError("each candidate must be an object")
        if item.get("eligibility_status") != "eligible":
            continue
        required = ("candidate_id", "event_id", "odds", "model_probability")
        if any(key not in item for key in required):
            continue
        odds = item["odds"]
        probability = item["model_probability"]
        if (
            isinstance(odds, bool) or not isinstance(odds, (int, float))
            or not math.isfinite(float(odds)) or odds <= 1
            or isinstance(probability, bool) or not isinstance(probability, (int, float))
            or not math.isfinite(float(probability)) or not 0 < probability < 1
        ):
            continue
        candidate_id = str(item["candidate_id"]).strip()
        event_id = str(item["event_id"]).strip()
        if not candidate_id or not event_id or candidate_id in seen:
            continue
        seen.add(candidate_id)
        eligible.append({**item, "odds": float(odds), "model_probability": float(probability)})
    if len(eligible) > MAX_CANDIDATES:
        raise ValueError("candidate pool exceeds the safety limit")
    return sorted(
        eligible,
        key=lambda item: (
            -(item["model_probability"] * item["odds"] - 1),
            -item["model_probability"],
            item["candidate_id"],
        ),
    )


def _make_slip(legs, number, mode):
    odds = math.prod(item["odds"] for item in legs)
    probability = math.prod(item["model_probability"] for item in legs)
    return {
        "slip_number": number,
        "mode": mode,
        "candidate_ids": [item["candidate_id"] for item in legs],
        "event_ids": [item["event_id"] for item in legs],
        "leg_count": len(legs),
        "combined_odds": odds,
        "estimated_probability": probability,
        "implied_probability": 1 / odds,
        "estimated_expected_value": probability * odds - 1,
        "probability_method": "cross_event_product_with_independence_assumption",
        "same_event_multi_market_enabled": False,
        "status": "proposed",
        "user_approval_required": True,
    }


def _within_odds(slip, objective):
    return (
        (objective["min_combined_odds"] is None
         or slip["combined_odds"] >= objective["min_combined_odds"])
        and (objective["max_combined_odds"] is None
             or slip["combined_odds"] <= objective["max_combined_odds"])
    )


def _combine(pool, objective):
    ranked = []
    evaluated = 0
    search_truncated = False
    upper = min(objective["max_legs"], len(pool))
    for size in range(objective["min_legs"], upper + 1):
        for legs in combinations(pool, size):
            if evaluated >= MAX_COMBINATION_EVALUATIONS:
                search_truncated = True
                break
            evaluated += 1
            events = [item["event_id"] for item in legs]
            if len(events) != len(set(events)):
                continue
            slip = _make_slip(legs, 0, "combine")
            if _within_odds(slip, objective):
                ranked.append((slip["estimated_expected_value"], slip["estimated_probability"], slip))
        if search_truncated:
            break
    ranked.sort(key=lambda item: (-item[0], -item[1], item[2]["candidate_ids"]))
    return [item[2] for item in ranked[:objective["slip_count"]]], search_truncated


def _distribute(pool, objective):
    uses = {}
    slips = []
    for _ in range(objective["slip_count"]):
        selected = []
        used_events = set()
        for candidate in pool:
            cid = candidate["candidate_id"]
            event_id = candidate["event_id"]
            if uses.get(cid, 0) >= objective["max_candidate_uses"]:
                continue
            if event_id in used_events:
                continue
            if len(selected) >= objective["max_legs"]:
                break
            selected.append(candidate)
            used_events.add(event_id)
        if len(selected) < objective["min_legs"]:
            continue
        slip = _make_slip(selected, len(slips) + 1, "distribute")
        if _within_odds(slip, objective):
            slips.append(slip)
            for candidate in selected:
                cid = candidate["candidate_id"]
                uses[cid] = uses.get(cid, 0) + 1
    return slips


def generate_slip_proposals(candidates, objective):
    """Return unapproved combine/distribute proposals; never places a bet."""
    config = _validate_objective(objective)
    pool = _prepare(candidates)
    modes = ("combine", "distribute") if config["mode"] == "both" else (config["mode"],)
    proposals = {}
    search_truncated = False
    for mode in modes:
        if mode == "combine":
            slips, truncated = _combine(pool, config)
            search_truncated = search_truncated or truncated
        else:
            slips = _distribute(pool, config)
        for index, slip in enumerate(slips, 1):
            slip["slip_number"] = index
        proposals[mode] = {
            "status": "proposed" if slips else "no_qualifying_slips",
            "slips": slips,
            "generated_count": len(slips),
            "candidate_pool_size": len(pool),
        }
    return {
        "mode": config["mode"],
        "objective": config,
        "proposals": proposals,
        "approval_required": True,
        "automated_bet_placement": False,
        "search_truncated": search_truncated,
        "safety_limits": {
            "max_candidates": MAX_CANDIDATES,
            "max_combination_evaluations": MAX_COMBINATION_EVALUATIONS,
            "max_slip_count": MAX_SLIP_COUNT,
            "max_legs": MAX_LEGS,
        },
        "warning": "Cross-event probability products assume independence; this is an estimate, not a guarantee. Same-event combinations are disabled.",
    }
