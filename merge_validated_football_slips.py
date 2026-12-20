"""Merge validated football-only proposals into the unified publishing feed.

The football endpoint is a separately generated, exact-scope validated stream.
The publisher consumes only automatic_multi_sport_internal.json, so this
adapter explicitly joins the two streams without weakening any model gates.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

from event_identity import canonical_event_id
from market_model_registry import get_validated_market_model


def _validated_football_slip(slip):
    legs = slip.get("legs") if isinstance(slip, dict) else None
    if not isinstance(legs, list) or len(legs) not in (2, 3):
        return False
    if slip.get("leg_count") != len(legs):
        return False
    for leg in legs:
        if not isinstance(leg, dict) or str(leg.get("sport", "")).lower() != "football":
            return False
        probability = leg.get("model_probability")
        if (
            leg.get("probability_source") != "independent_model"
            or isinstance(probability, bool)
            or not isinstance(probability, (int, float))
            or not 0 < float(probability) < 1
        ):
            return False
        if get_validated_market_model(
            leg.get("model_version"),
            leg.get("sport"),
            leg.get("competition_id"),
            leg.get("market"),
        ) is None:
            return False
    return True


def _fixture_signature(slip):
    legs = slip["legs"]
    return tuple(sorted(
        canonical_event_id(
            leg.get("sport") or leg.get("sport_name"),
            leg.get("competition_id") or leg.get("competition"),
            leg.get("participant_a"),
            leg.get("participant_b"),
            leg.get("kickoff"),
        )
        for leg in legs
    ))


def merge_proposals(multi_sport, football, *, generated_at=None, max_slips=10):
    """Return one publishing payload, admitting validated football slips under the daily cap."""
    if not isinstance(max_slips, int) or isinstance(max_slips, bool) or max_slips < 0:
        raise ValueError("max_slips must be a non-negative integer.")
    result = dict(multi_sport) if isinstance(multi_sport, dict) else {}
    raw_result_slips = list(result.get("slips") or [])
    if not all(isinstance(item, dict) for item in raw_result_slips):
        raise ValueError("Multi-sport slips collection is invalid.")
    result_slips = raw_result_slips[:max_slips]
    multi_sport_capped = len(raw_result_slips) - len(result_slips)

    signatures = {_fixture_signature(slip) for slip in result_slips}
    accepted, rejected, duplicates, capped = [], 0, 0, 0
    football_slips = football.get("slips", []) if isinstance(football, dict) else []
    if not isinstance(football_slips, list):
        raise ValueError("Football slips collection is invalid.")

    for slip in football_slips:
        if not _validated_football_slip(slip):
            rejected += 1
            continue
        signature = _fixture_signature(slip)
        if signature in signatures:
            duplicates += 1
            continue
        signatures.add(signature)
        if len(result_slips) + len(accepted) >= max_slips:
            capped += 1
            continue
        accepted.append(slip)

    result["slips"] = result_slips + accepted
    result["candidate_pool"] = list(result.get("candidate_pool") or []) + list(
        football.get("candidate_pool") or [] if isinstance(football, dict) else []
    )
    result["candidate_count"] = len(result["candidate_pool"])
    result["total_candidate_count"] = result["candidate_count"]
    result["eligible_slip_count"] = len(result["slips"])
    result["total_eligible_slip_count"] = len(result["slips"])
    result["football_slips_merged_count"] = len(accepted)
    result["football_slips_rejected_unvalidated_count"] = rejected
    result["football_slips_duplicate_count"] = duplicates
    result["football_slips_capped_count"] = capped
    result["multi_sport_slips_capped_count"] = multi_sport_capped
    result["daily_slip_cap"] = max_slips
    result["source_streams"] = ["multi_sport", "validated_football_1x2"]
    result["generated_at"] = generated_at or datetime.now(timezone.utc).isoformat()
    result["preview"] = False
    return result


def main():
    multi_path = Path(os.getenv("MULTI_SPORT_SLIPS_JSON", "automatic_multi_sport_internal.json"))
    football_path = Path(os.getenv("FOOTBALL_SLIPS_JSON", "football_booking_slips.json"))
    if not multi_path.exists():
        raise SystemExit("Unified multi-sport generator output is missing; refusing to create a publishing feed.")
    try:
        multi = json.loads(multi_path.read_text(encoding="utf-8"))
        football = json.loads(football_path.read_text(encoding="utf-8")) if football_path.exists() else {}
        merged = merge_proposals(multi, football)
    except (OSError, json.JSONDecodeError, TypeError, ValueError) as error:
        raise SystemExit(f"Could not safely merge proposal feeds: {error}") from error

    temporary = multi_path.with_name(multi_path.name + ".tmp")
    temporary.write_text(json.dumps(merged, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(multi_path)
    print(json.dumps({
        "multi_sport_slips": len(multi.get("slips") or []),
        "football_slips_received": len(football.get("slips") or []) if isinstance(football, dict) else 0,
        "football_slips_merged": merged["football_slips_merged_count"],
        "football_slips_rejected_unvalidated": merged["football_slips_rejected_unvalidated_count"],
        "football_slips_duplicate": merged["football_slips_duplicate_count"],
        "football_slips_capped": merged["football_slips_capped_count"],
        "multi_sport_slips_capped": merged["multi_sport_slips_capped_count"],
        "daily_slip_cap": merged["daily_slip_cap"],
        "unified_slip_count": len(merged["slips"]),
    }, indent=2))


if __name__ == "__main__":
    main()
