"""Unify existing match-risk warnings into an auditable trap score."""

def assess_trap(*, risk=None, draw_risk=None, challenger=None,
                value=None, market_available=False):
    score = 0
    flags = []
    observed = 0

    if isinstance(risk, dict):
        observed += 1
        level = str(risk.get("level", "unknown")).lower()
        if level == "high":
            score += 25
            flags.append("High hidden-risk assessment")
        elif level == "caution":
            score += 12
            flags.append("Hidden-risk caution")
        elif level == "unknown":
            score += 12
            flags.append("Hidden-risk assessment unavailable")

    if isinstance(draw_risk, dict):
        observed += 1
        level = str(draw_risk.get("level", "unknown")).lower()
        if level == "high":
            score += 20
            flags.append("High draw risk")
        elif level == "elevated":
            score += 10
            flags.append("Elevated draw risk")
        elif level == "unknown":
            score += 10
            flags.append("Draw-risk data unavailable")

    if isinstance(challenger, dict):
        observed += 1
        agrees = challenger.get("agrees")
        if agrees is False:
            score += 20
            flags.append("Independent challenger disagrees")
        elif agrees is None:
            score += 8
            flags.append("Independent challenger unavailable")

    if isinstance(value, dict):
        observed += 1
        if value.get("available") is False:
            score += 8
            flags.append("Bookmaker value comparison unavailable")
        elif value.get("ev") is not None and value["ev"] <= 0:
            score += 10
            flags.append("No positive expected value at listed price")

    if not market_available:
        score += 10
        flags.append("Bookmaker market data unavailable")
    else:
        observed += 1

    if observed == 0:
        return {
            "score": 0,
            "level": "UNKNOWN",
            "flags": ["Insufficient risk evidence"],
        }

    score = min(score, 100)
    level = "TRAP" if score >= 50 else "CAUTION" if score >= 25 else "CLEAR"
    return {"score": score, "level": level, "flags": flags}
