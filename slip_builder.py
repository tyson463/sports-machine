import csv
import glob
import os
from datetime import datetime, timezone
from itertools import combinations

from correlation_detector import assess_correlation
from win_mode import evaluate_win_mode

MIN_ODDS = 2.50
MAX_ODDS = 3.00
ODDS_TARGET_SLIPS = 10
ODDS_TARGET_LEG_SIZES = (2, 3, 4, 5)
MAX_POOL = 30
MAX_USES = 2
FIELDS = ["slip", "slip_type", "legs", "leg_count", "combined_odds",
          "win_chance", "ev", "risk", "correlation", "weak_leg", "notes"]


def num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def leg_from_row(row, today):
    if row.get("win_approved") != "yes":
        return None
    # Re-check strict approval inside the builder; never trust a caller flag alone.
    try:
        strict_blend_probability = float(row.get("blend_prob"))
    except (TypeError, ValueError):
        return None
    strict_gate = evaluate_win_mode(
        row.get("pick"),
        str(row.get("confidence") or "").strip().lower(),
        market=str(row.get("market_pick") or "").strip().lower(),
        blend_pick=str(row.get("blend_pick") or "").strip().lower(),
        blend_prob=strict_blend_probability,
        strict=True,
    )
    if not strict_gate["approved"]:
        return None
    if str(row.get("trap_level", "")).upper() == "TRAP":
        return None
    if (row.get("match_date") or "") < today:
        return None
    if row.get("day_status", "").upper() in ("BAD", "UNKNOWN"):
        return None
    side = row.get("pick")
    if side not in ("home", "away"):
        return None
    odds = num(row.get("odds_" + side))
    prob = num(row.get("blend_prob"))
    if odds is None or odds <= 1 or prob is None or not 0 < prob < 1:
        return None
    team = row["home"] if side == "home" else row["away"]
    flags = []
    if row.get("draw_risk") in ("elevated", "high"):
        flags.append("draw risk " + row["draw_risk"])
    if row.get("risk_level") in ("caution", "high"):
        flags.append("hidden risk " + row["risk_level"])
    if row.get("challenger_agrees") == "no":
        flags.append("challenger disagrees")
    if str(row.get("trap_level", "")).upper() == "CAUTION":
        flags.append("trap caution")
    return {
        "key": (row["match_date"], row["home"], row["away"]),
        "team": team,
        "league": row.get("league", ""),
        "label": team + " to win (" + row["home"] + " v " + row["away"]
                 + ", " + row["match_date"] + ")",
        "prob": prob, "odds": odds, "flags": flags,
    }


def _candidate(combo, slip_type):
    odds = 1.0
    prob = 1.0
    for leg in combo:
        odds *= leg["odds"]
        prob *= leg["prob"]
    correlation = assess_correlation(list(combo))
    if correlation["level"] == "high":
        return None
    league_counts = {}
    for leg in combo:
        league = str(leg.get("league", "")).strip().casefold()
        if league:
            league_counts[league] = league_counts.get(league, 0) + 1
    if any(count > 2 for count in league_counts.values()):
        return None
    flagged = sum(1 for leg in combo if leg["flags"])
    return {
        "type": slip_type,
        "legs": list(combo),
        "odds": odds,
        "prob": prob,
        "ev": prob * odds - 1,
        "flagged": flagged,
        "risk": "no flagged risks" if flagged == 0 and correlation["level"] == "none"
                and max(league_counts.values(), default=0) < 2 else "higher risk",
        "weak": min(combo, key=lambda leg: leg["prob"])["label"],
        "correlation": correlation,
    }


def _select(candidates, limit, uses, per_leg_cap):
    remaining = list(candidates)
    chosen = []
    while remaining and len(chosen) < limit:
        eligible = [
            candidate for candidate in remaining
            if all(uses.get(leg["key"], 0) < per_leg_cap
                   for leg in candidate["legs"])
        ]
        if not eligible:
            break
        candidate = min(
            eligible,
            key=lambda item: (
                max(uses.get(leg["key"], 0) for leg in item["legs"]),
                sum(uses.get(leg["key"], 0) for leg in item["legs"]),
                item["flagged"],
                -item["ev"],
                -item["prob"],
            ),
        )
        remaining.remove(candidate)
        for leg in candidate["legs"]:
            uses[leg["key"]] = uses.get(leg["key"], 0) + 1
        chosen.append(candidate)
    return chosen


def build_slips(rows, today):
    rows = rows if isinstance(rows, list) else []
    day_statuses = {str(row.get("day_status", "")).upper() for row in rows}
    if "BAD" in day_statuses or "UNKNOWN" in day_statuses:
        return []

    unique = {}
    for row in rows:
        leg = leg_from_row(row, today)
        if leg:
            unique.setdefault(leg["key"], leg)
    pool = sorted(unique.values(), key=lambda leg: leg["prob"], reverse=True)
    pool = pool[:MAX_POOL]
    if len(pool) < 2:
        return []

    odds_candidates = []
    for size in ODDS_TARGET_LEG_SIZES:
        if size > len(pool):
            continue
        for combo in combinations(pool, size):
            if len({leg["team"].casefold() for leg in combo}) != size:
                continue
            candidate = _candidate(combo, "odds_target")
            if candidate and MIN_ODDS <= candidate["odds"] <= MAX_ODDS:
                odds_candidates.append(candidate)
    odds_candidates.sort(key=lambda item: (
        item["correlation"]["level"] != "none",
        item["flagged"], -item["ev"], -item["prob"]
    ))

    odds_uses = {}
    odds_slips = _select(
        odds_candidates, ODDS_TARGET_SLIPS, odds_uses, MAX_USES
    )

    # Long exact-ten accumulators are intentionally disabled.
    # Return only smaller odds-target proposals; never pad a weak pool.
    return odds_slips


def describe(number, slip):
    lines = [
        "Slip " + str(number) + " [" + slip["type"] + "]: "
        + str(len(slip["legs"])) + " legs, odds "
        + format(slip["odds"], ".2f")
        + ", estimated win chance " + format(slip["prob"], ".2%")
        + " (break-even " + format(1 / slip["odds"], ".2%") + "), "
        + slip["risk"] + " (experimental probability estimate; independence assumed)"
    ]
    for leg in slip["legs"]:
        note = " [" + ", ".join(leg["flags"]) + "]" if leg["flags"] else ""
        lines.append("  - " + leg["label"] + ", "
                     + format(leg["prob"], ".1%") + ", odds "
                     + format(leg["odds"], ".2f") + note)
    lines.append("  Correlation: " + slip["correlation"]["level"])
    lines.append("  Weakest leg: " + slip["weak"])
    return lines


def main():
    files = sorted(glob.glob(os.path.join("picks", "picks_*.csv")))
    if not files:
        print("No picks files found.")
        return
    today = datetime.now(timezone.utc).date().isoformat()
    with open(files[-1], newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    slips = build_slips(rows, today)
    odds_count = sum(1 for slip in slips if slip["type"] == "odds_target")
    print("Slip builder for " + today + " (from "
          + os.path.basename(files[-1]) + ")")
    print(f"Odds-target slips: {odds_count}/{ODDS_TARGET_SLIPS} "
          f"(combined odds {MIN_ODDS:.2f}-{MAX_ODDS:.2f})")
    print("Exact-ten accumulators: disabled")
    if not slips:
        print("No slip qualifies today. No forced slips.")
        return
    output = []
    for number, slip in enumerate(slips, 1):
        for line in describe(number, slip):
            print(line)
        output.append({
            "slip": number,
            "slip_type": slip["type"],
            "legs": " + ".join(leg["label"] for leg in slip["legs"]),
            "leg_count": len(slip["legs"]),
            "combined_odds": round(slip["odds"], 4),
            "win_chance": round(slip["prob"], 6),
            "ev": round(slip["ev"], 4),
            "risk": slip["risk"],
            "correlation": slip["correlation"]["level"],
            "weak_leg": slip["weak"],
            "notes": "; ".join(
                flag for leg in slip["legs"] for flag in leg["flags"]
            ),
        })
    os.makedirs("slips", exist_ok=True)
    path = os.path.join("slips", "slips_" + today + ".csv")
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(output)


if __name__ == "__main__":
    main()
