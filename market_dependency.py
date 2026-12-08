"""Structural dependency and conflict checks for market selections.

This module does not estimate correlation or joint probabilities. It identifies
same-event exposure and obvious mutually exclusive outcomes. It never certifies
that marginal probabilities from separate events are independent.
"""
import math


def _norm(value):
    if not isinstance(value, str):
        return ""
    return value.strip().casefold().replace("-", "_").replace(" ", "_")


def _point(value):
    if value is None:
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return str(value).strip().casefold()
    if not math.isfinite(numeric):
        raise ValueError("line point must be finite")
    return numeric


def _outcome_family(market):
    market = _norm(market)
    if market in {"1x2", "match_winner", "moneyline"}:
        return "three_way" if market == "1x2" else "winner"
    if market in {"totals", "game_totals", "team_totals", "corners", "cards",
                  "both_teams_to_score", "double_chance", "draw_no_bet",
                  "asian_handicap", "spread", "point_spread"}:
        return market
    return market


def _is_opposite(a, b):
    pairs = {
        frozenset(("over", "under")),
        frozenset(("yes", "no")),
        frozenset(("home", "away")),
        frozenset(("1", "2")),
        frozenset(("home_win", "away_win")),
    }
    return frozenset((a, b)) in pairs


def analyze_market_dependencies(selections):
    """Return event groups, structural conflicts and unmodelled dependencies."""
    if not isinstance(selections, list):
        raise ValueError("selections must be a list")
    for item in selections:
        if not isinstance(item, dict):
            raise ValueError("each selection must be an object")
        if not _norm(item.get("event_id")):
            raise ValueError("each selection requires a string event_id")
        if not _norm(item.get("market")):
            raise ValueError("each selection requires a string market")
        if not _norm(item.get("selection")):
            raise ValueError("each selection requires a string selection")
        _point(item.get("point"))

    groups = {}
    for index, item in enumerate(selections):
        groups.setdefault(str(item["event_id"]).strip(), []).append((index, item))

    conflicts = []
    dependent_groups = []
    for event_id, entries in sorted(groups.items()):
        if len(entries) < 2:
            continue
        dependent_groups.append({
            "event_id": event_id,
            "selection_indexes": [index for index, _ in entries],
            "selection_count": len(entries),
            "status": "joint_model_required",
            "reason": "Multiple selections share one event; marginal probabilities cannot be multiplied safely.",
        })
        for offset, (left_index, left) in enumerate(entries):
            for right_index, right in entries[offset + 1:]:
                left_market = _outcome_family(left["market"])
                right_market = _outcome_family(right["market"])
                same_market = left_market == right_market
                same_point = _point(left.get("point")) == _point(right.get("point"))
                left_outcome = _norm(left["selection"])
                right_outcome = _norm(right["selection"])
                if same_market and same_point and left_outcome == right_outcome:
                    conflicts.append({
                        "event_id": event_id,
                        "selection_indexes": [left_index, right_index],
                        "type": "duplicate_selection",
                        "reason": "The same event market, selection and line appear more than once.",
                    })
                elif same_market and same_point and (
                    _is_opposite(left_outcome, right_outcome)
                    or (
                        left_market == "three_way"
                        and left_outcome != right_outcome
                        and left_outcome in {"home", "draw", "away", "1", "x", "2"}
                        and right_outcome in {"home", "draw", "away", "1", "x", "2"}
                    )
                ):
                    conflicts.append({
                        "event_id": event_id,
                        "selection_indexes": [left_index, right_index],
                        "type": "mutually_exclusive_outcomes",
                        "reason": "Selections are opposite outcomes of the same market and line.",
                    })

    return {
        "selection_count": len(selections),
        "event_count": len(groups),
        "same_event_groups": dependent_groups,
        "conflicts": conflicts,
        "joint_probability_status": (
            "not_estimated" if len(selections) > 1 else "not_required_for_single_selection"
        ),
        "cross_event_dependence_status": (
            "not_assessed" if len(selections) > 1 else "not_applicable"
        ),
        "safe_to_multiply_marginals": len(selections) <= 1,
        "warning": (
            "Structural checks only. Cross-event dependence is not assessed, "
            "so multiple marginal probabilities are never certified as independent."
        ),
    }
