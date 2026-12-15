MIN_BLEND_PROB = 0.70


def evaluate_win_mode(pick, confidence, market=None, blend_pick=None,
                      blend_prob=None, strict=False):
    """
    Approve outright home or away predictions.

    Strict mode is the production gate: the independent model must report
    high confidence, the market and blended signal must agree, and the
    blended win probability must clear the configured threshold.
    """

    def reject(reason):
        return {"approved": False, "selection": None, "reason": reason}

    if pick not in ("home", "away"):
        return reject("Draw or invalid outcome rejected")

    if confidence not in ("medium", "high"):
        return reject("Low or unknown confidence rejected")

    if strict:
        # A strong market blend must not upgrade a weak underlying model.
        if confidence != "high":
            return reject("Strict mode requires high model confidence")
        if market not in ("home", "away"):
            return reject("No valid bookmaker market signal")
        if market != pick:
            return reject("Market signal disagrees with model pick")
        if blend_pick != pick:
            return reject("Blend disagrees with engine pick")
        if (
            not isinstance(blend_prob, (int, float))
            or isinstance(blend_prob, bool)
            or not 0 <= blend_prob <= 1
        ):
            return reject("Invalid blended probability")
        if blend_prob < MIN_BLEND_PROB:
            return reject(
                "Win probability below " + format(MIN_BLEND_PROB, ".0%")
            )

    return {
        "approved": True,
        "selection": pick,
        "reason": (
            "Strict win candidate approved"
            if strict else "Outright win candidate approved"
        ),
    }


DAILY_WIN_TARGET = 10
SETTLED_WIN_STATUSES = {"won", "lost"}


def evaluate_daily_win_mission(slips, target=DAILY_WIN_TARGET):
    """Measure the daily mission from settled slip outcomes only.

    Generated, pending, void, rejected, or duplicated slips never count as wins.
    This is a scorecard, not a promise that the target can be achieved.
    """
    if not isinstance(slips, list):
        raise ValueError("slips must be a list")
    if isinstance(target, bool) or not isinstance(target, int) or target < 1:
        raise ValueError("target must be a positive integer")

    seen_ids = set()
    wins = losses = pending = void = invalid = 0
    for slip in slips:
        if not isinstance(slip, dict):
            invalid += 1
            continue
        slip_id = slip.get("slip_id")
        if slip_id is not None:
            if not isinstance(slip_id, str) or not slip_id.strip():
                invalid += 1
                continue
            if slip_id in seen_ids:
                invalid += 1
                continue
            seen_ids.add(slip_id)

        status = str(slip.get("status", "")).strip().casefold()
        if status == "won":
            wins += 1
        elif status == "lost":
            losses += 1
        elif status in {"pending", "proposed", "open"}:
            pending += 1
        elif status in {"void", "cancelled", "canceled"}:
            void += 1
        else:
            invalid += 1

    settled = wins + losses
    return {
        "mission": "TEN_DAILY_WINS",
        "daily_winning_slip_target": target,
        "winning_slips": wins,
        "losing_slips": losses,
        "settled_slips": settled,
        "pending_slips": pending,
        "void_slips": void,
        "invalid_or_duplicate_records": invalid,
        "target_met": wins >= target,
        "target_remaining": max(0, target - wins),
        "win_rate": round(wins / settled, 4) if settled else None,
        "performance_status": (
            "TARGET_MET" if wins >= target
            else "IN_PROGRESS" if pending
            else "TARGET_NOT_MET"
        ),
        "discipline_rule": (
            "Never create or approve weak selections to fill the target; "
            "only settled winning slips count."
        ),
    }
