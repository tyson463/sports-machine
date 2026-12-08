"""Evidence-based day-level risk assessment for the fixture landscape.

The detector only uses signals already present in the pipeline. It does not
pretend to know derby status, European travel/fatigue, or late team news when
those data have not been supplied.
"""

from math import ceil


def assess_bad_day(fixtures, picks, warnings=None):
    fixtures = fixtures if isinstance(fixtures, list) else []
    picks = picks if isinstance(picks, list) else []
    warnings = warnings if isinstance(warnings, list) else []

    if not fixtures:
        return {
            "classification": "UNKNOWN",
            "flags": ["No fixtures available to assess"],
            "evidence": {"fixtures": 0, "analysed": len(picks)},
            "recommendation": "Do not build slips without a fixture landscape",
        }

    flags = []
    high_risk = sum(1 for p in picks if (p.get("risk") or {}).get("level") == "high")
    caution_risk = sum(
        1 for p in picks if (p.get("risk") or {}).get("level") == "caution"
    )
    high_draw = sum(
        1 for p in picks if (p.get("drawrisk") or {}).get("level") == "high"
    )
    elevated_draw = sum(
        1 for p in picks if (p.get("drawrisk") or {}).get("level") == "elevated"
    )
    disagreements = sum(
        1 for p in picks
        if (p.get("challenger") or {}).get("agrees") is False
    )
    trap_rated = sum(
        1 for p in picks
        if str((p.get("trap") or {}).get("level", "")).upper() == "TRAP"
    )
    missing_odds = sum(1 for p in picks if not p.get("odds"))
    unanalysed = max(0, len(fixtures) - len(picks))

    if unanalysed:
        flags.append(f"{unanalysed} fixture(s) were not analysed")
    if warnings:
        flags.append(f"{len(warnings)} data warning(s) reported")
    if missing_odds:
        flags.append(f"{missing_odds} analysed fixture(s) have no bookmaker odds")
    if high_risk:
        flags.append(f"{high_risk} pick(s) have high hidden-risk flags")
    if caution_risk:
        flags.append(f"{caution_risk} pick(s) have caution-level hidden risk")
    if high_draw:
        flags.append(f"{high_draw} pick(s) have high draw risk")
    if elevated_draw:
        flags.append(f"{elevated_draw} pick(s) have elevated draw risk")
    if disagreements:
        flags.append(f"{disagreements} pick(s) challenged by the independent model")
    if trap_rated:
        flags.append(f"{trap_rated} pick(s) have a TRAP-level assessment")

    if not picks:
        classification = "UNKNOWN"
        recommendation = "Insufficient analysed fixtures; do not build slips"
    elif (
        high_risk + high_draw >= max(2, ceil(len(picks) * 0.5))
        or trap_rated >= max(2, ceil(len(picks) * 0.5))
    ):
        classification = "BAD"
        recommendation = "Skip or sharply reduce exposure; do not force slips"
    elif flags:
        classification = "MIXED"
        recommendation = "Proceed cautiously; only use selections that pass every check"
    else:
        classification = "GOOD"
        recommendation = "Normal review may continue; this is not a guarantee"

    return {
        "classification": classification,
        "flags": flags,
        "evidence": {
            "fixtures": len(fixtures),
            "analysed": len(picks),
            "unanalysed": unanalysed,
            "high_hidden_risk": high_risk,
            "caution_hidden_risk": caution_risk,
            "high_draw_risk": high_draw,
            "elevated_draw_risk": elevated_draw,
            "challenger_disagreements": disagreements,
            "trap_rated": trap_rated,
            "missing_odds": missing_odds,
            "data_warnings": len(warnings),
        },
        "recommendation": recommendation,
    }
