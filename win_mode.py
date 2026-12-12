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
