"""Detect shared risks and concentration inside a proposed slip."""


def assess_correlation(legs):
    legs = legs if isinstance(legs, list) else []
    reasons = []

    fixtures = [
        (leg.get("key") or ()) for leg in legs
    ]
    fixtures = [key for key in fixtures if key]
    if len(fixtures) != len(set(fixtures)):
        reasons.append("Duplicate fixture in slip")

    teams = [str(leg.get("team", "")).strip().lower()
             for leg in legs if leg.get("team")]
    if len(teams) != len(set(teams)):
        reasons.append("Repeated team exposure")

    leagues = [str(leg.get("league", "")).strip().upper()
               for leg in legs if leg.get("league")]
    league_counts = {}
    for league in leagues:
        league_counts[league] = league_counts.get(league, 0) + 1
    if any(count >= 3 for count in league_counts.values()):
        reasons.append("Three or more selections from one league")

    shared_flags = set(legs[0].get("flags", [])) if legs else set()
    for leg in legs[1:]:
        shared_flags.intersection_update(leg.get("flags", []))
    if shared_flags:
        reasons.append("Shared risk signal: " + ", ".join(sorted(shared_flags)))

    if reasons:
        level = "high"
    elif any(count == 2 for count in league_counts.values()):
        level = "caution"
        reasons.append("Two selections from the same league")
    else:
        level = "none"

    return {"level": level, "flags": reasons}
