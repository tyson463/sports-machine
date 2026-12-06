def evaluate_win_mode(pick, confidence):
    """
    Approve outright home or away predictions.
    Preserve the original prediction and confidence.
    """

    if pick not in ("home", "away"):
        return {
            "approved": False,
            "selection": None,
            "reason": "Draw or invalid outcome rejected",
        }

    if confidence == "low":
        return {
            "approved": False,
            "selection": None,
            "reason": "Low confidence rejected",
        }

    return {
        "approved": True,
        "selection": pick,
        "reason": "Outright win candidate approved",
    }
