"""Internal orchestration from verified market quotes to a versioned proposal.

The caller must provide model estimates from trusted server-side model code.
This module exposes no HTTP endpoint and never places bets.
"""
from datetime import datetime, timezone

from market_selection_service import build_market_candidates
from multi_market_optimizer import generate_slip_proposals
from slip_proposal_store import create_proposal


def run_market_proposal_pipeline(
    connection,
    event_inputs,
    objective,
    *,
    optimizer_version,
    now=None,
    proposal_id=None,
):
    """Analyze multiple events, optimize eligible candidates, and persist proposals."""
    if not isinstance(event_inputs, list) or not event_inputs:
        raise ValueError("event_inputs must be a non-empty list")
    if not isinstance(objective, dict):
        raise ValueError("objective must be an object")
    if not isinstance(optimizer_version, str) or not optimizer_version.strip():
        raise ValueError("optimizer_version is required")
    now = now or datetime.now(timezone.utc)
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    candidates = []
    for item in event_inputs:
        if not isinstance(item, dict):
            raise ValueError("each event input must be an object")
        if "event" not in item or "quotes" not in item:
            raise ValueError("each event input requires event and quotes")
        candidates.extend(build_market_candidates(
            item["event"],
            item["quotes"],
            model_estimates=item.get("model_estimates"),
            now=now,
            max_age_seconds=item.get("max_age_seconds", 300),
        ))

    eligible = [
        candidate for candidate in candidates
        if candidate["eligibility_status"] == "eligible"
    ]
    excluded_count = len(candidates) - len(eligible)
    if not eligible:
        return {
            "status": "no_eligible_candidates",
            "candidate_count": len(candidates),
            "eligible_count": 0,
            "excluded_count": excluded_count,
            "proposal": None,
        }

    optimized = generate_slip_proposals(eligible, objective)
    # Preserve every evaluated candidate's quote and model provenance inside
    # the immutable proposal snapshot so later reviews are reproducible.
    optimized["candidate_snapshots"] = candidates
    optimized["candidate_count"] = len(candidates)
    optimized["eligible_candidate_count"] = len(eligible)
    optimized["excluded_candidate_count"] = excluded_count
    generated = sum(
        mode.get("generated_count", 0)
        for mode in optimized["proposals"].values()
    )
    if generated == 0:
        return {
            "status": "no_qualifying_slips",
            "candidate_count": len(candidates),
            "eligible_count": len(eligible),
            "excluded_count": excluded_count,
            "proposal": optimized,
            "stored": False,
        }

    created = create_proposal(
        connection,
        optimized,
        objective,
        optimizer_version=optimizer_version.strip(),
        created_at=now.isoformat(),
        proposal_id=proposal_id,
    )
    return {
        "status": "proposal_stored",
        "candidate_count": len(candidates),
        "eligible_count": len(eligible),
        "excluded_count": excluded_count,
        "proposal": optimized,
        "storage": created,
    }
