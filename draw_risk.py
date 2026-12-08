from value_check import fair_probs

ENGINE_DRAW = 0.28
MARKET_DRAW = 0.30


def draw_risk(probs, odds):
    """Flag matches where a draw is unusually likely."""
    engine = probs.get("draw") if isinstance(probs, dict) else None
    fair = fair_probs(odds)
    market = fair["draw"] if fair else None
    if engine is None and market is None:
        return {"level": "unknown", "note": "No draw probability available"}
    notes = []
    if engine is not None and engine >= ENGINE_DRAW:
        notes.append("Engine draw chance " + format(engine, ".0%"))
    if market is not None and market >= MARKET_DRAW:
        notes.append("Market draw chance " + format(market, ".0%"))
    if not notes:
        return {"level": "low", "note": "Draw not especially likely"}
    level = "high" if len(notes) == 2 else "elevated"
    return {"level": level, "note": "; ".join(notes)}
