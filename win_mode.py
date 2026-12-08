MIN_BLEND_PROB = 0.70


def evaluate_win_mode(pick, confidence, market=None, blend_pick=None,
                      blend_prob=None, strict=False):
    """
    Approve outright home or away predictions.
    Strict mode also needs the bookmaker and the blend to agree,
    and a minimum blended win probability.
    """

    def reject(reason):
        return {"approved": False, "selection": None, "reason": reason}

    if pick not in ("home", "away"):
        return reject("Draw or invalid outcome rejected")

    if confidence == "low":
        return reject("Low confidence rejected")

    if strict:
        if not market:
            return reject("No bookmaker odds to confirm")
        if market != pick:
            return reject("Bookmaker favourite disagrees")
        if blend_pick != pick:
            return reject("Blend disagrees with engine pick")
        if blend_prob is None or blend_prob < MIN_BLEND_PROB:
            return reject(
                "Win probability below " + format(MIN_BLEND_PROB, ".0%")
            )

    return {
        "approved": True,
        "selection": pick,
        "reason": "Outright win candidate approved",
    }
