from picks_helpers import CALIBRATION

INDEX = {"home": 0, "draw": 1, "away": 2}


def _num(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 1 else None


def fair_probs(odds):
    """Bookmaker probabilities with the margin removed."""
    if not odds or len(odds) != 3:
        return None
    nums = [_num(o) for o in odds]
    if any(n is None for n in nums):
        return None
    inv = [1 / n for n in nums]
    total = sum(inv)
    return {"home": inv[0] / total, "draw": inv[1] / total,
            "away": inv[2] / total}


def calibrate(prob):
    """Turn the engine's probability into how often it really won."""
    points = sorted(CALIBRATION)
    if prob <= points[0][0]:
        return prob
    if prob >= points[-1][0]:
        return points[-1][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x0 <= prob <= x1:
            return y0 + (y1 - y0) * (prob - x0) / (x1 - x0)
    return prob


def value_check(engine_prob, pick, odds):
    if pick not in INDEX or engine_prob is None:
        return {"available": False, "ev": None, "gap": None, "note": "No pick"}
    fair = fair_probs(odds)
    if fair is None:
        return {"available": False, "ev": None, "gap": None,
                "note": "No bookmaker odds"}
    decimal = _num(odds[INDEX[pick]])
    calibrated = calibrate(engine_prob)
    ev = calibrated * decimal - 1
    gap = calibrated - fair[pick]
    if ev > 0:
        note = "Engine sees value"
    else:
        note = "No value at this price"
    return {"available": True, "ev": round(ev, 3), "gap": round(gap, 3),
            "note": note}
