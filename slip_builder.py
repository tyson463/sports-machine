import csv
import glob
import os
from datetime import datetime, timezone
from itertools import combinations

from correlation_detector import assess_correlation

MIN_ODDS = 2.50
MAX_ODDS = 3.00
LEG_SIZES = (2, 3)
MAX_SLIPS = 10
MAX_USES = 2
MAX_LEGS = 12
FIELDS = ["slip", "legs", "combined_odds", "win_chance", "ev", "risk",
          "weak_leg", "notes"]


def num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def leg_from_row(row, today):
    if row.get("win_approved") != "yes":
        return None
    if (row.get("match_date") or "") < today:
        return None
    side = row.get("pick")
    if side not in ("home", "away"):
        return None
    odds = num(row.get("odds_" + side))
    prob = num(row.get("blend_prob"))
    if odds is None or odds <= 1 or prob is None:
        return None
    team = row["home"] if side == "home" else row["away"]
    flags = []
    if row.get("draw_risk") in ("elevated", "high"):
        flags.append("draw risk " + row["draw_risk"])
    if row.get("risk_level") in ("caution", "high"):
        flags.append("hidden risk " + row["risk_level"])
    if row.get("challenger_agrees") == "no":
        flags.append("challenger disagrees")
    return {
        "key": (row["match_date"], row["home"], row["away"]),
        "team": team,
        "league": row.get("league", ""),
        "label": team + " to win (" + row["home"] + " v " + row["away"]
                 + ", " + row["match_date"] + ")",
        "prob": prob, "odds": odds, "flags": flags,
    }


def build_slips(rows, today):
    day_statuses = {str(row.get("day_status", "")).upper() for row in rows}
    if "BAD" in day_statuses or "UNKNOWN" in day_statuses:
        return []

    legs = {}
    for row in rows:
        leg = leg_from_row(row, today)
        if leg and leg["key"] not in legs:
            legs[leg["key"]] = leg
    pool = sorted(legs.values(), key=lambda l: l["prob"], reverse=True)
    pool = pool[:MAX_LEGS]

    candidates = []
    for size in LEG_SIZES:
        for combo in combinations(pool, size):
            if len({l["team"] for l in combo}) < size:
                continue
            odds = 1.0
            prob = 1.0
            for leg in combo:
                odds *= leg["odds"]
                prob *= leg["prob"]
            if not MIN_ODDS <= odds <= MAX_ODDS:
                continue
            correlation = assess_correlation(list(combo))
            if correlation["level"] == "high":
                continue
            flagged = sum(1 for l in combo if l["flags"])
            candidates.append({
                "legs": list(combo), "odds": odds, "prob": prob,
                "ev": prob * odds - 1, "flagged": flagged,
                "risk": "lower risk" if flagged == 0 else "higher risk",
                "weak": min(combo, key=lambda l: l["prob"])["label"],
                "correlation": correlation,
            })
    candidates.sort(key=lambda c: (
        c["correlation"]["level"] != "none", c["flagged"], -c["ev"]
    ))

    chosen = []
    uses = {}
    for cand in candidates:
        if len(chosen) >= MAX_SLIPS:
            break
        if any(uses.get(l["key"], 0) >= MAX_USES for l in cand["legs"]):
            continue
        for leg in cand["legs"]:
            uses[leg["key"]] = uses.get(leg["key"], 0) + 1
        chosen.append(cand)
    return chosen


def describe(number, slip):
    lines = ["Slip " + str(number) + ": odds " + format(slip["odds"], ".2f")
             + ", estimated win chance " + format(slip["prob"], ".0%")
             + " (break-even " + format(1 / slip["odds"], ".0%") + "), "
             + slip["risk"]]
    for leg in slip["legs"]:
        note = " [" + ", ".join(leg["flags"]) + "]" if leg["flags"] else ""
        lines.append("  - " + leg["label"] + ", " + format(leg["prob"], ".0%")
                     + ", odds " + format(leg["odds"], ".2f") + note)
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
    print("Slip builder for " + today + " (from "
          + os.path.basename(files[-1]) + ")")
    if not slips:
        print("No slip qualifies today. No forced slips.")
        return
    out = []
    for number, slip in enumerate(slips, 1):
        for line in describe(number, slip):
            print(line)
        out.append({
            "slip": number,
            "legs": " + ".join(l["label"] for l in slip["legs"]),
            "combined_odds": round(slip["odds"], 2),
            "win_chance": round(slip["prob"], 3),
            "ev": round(slip["ev"], 3),
            "risk": slip["risk"], "weak_leg": slip["weak"],
            "notes": "; ".join(f for l in slip["legs"] for f in l["flags"]),
        })
    os.makedirs("slips", exist_ok=True)
    path = os.path.join("slips", "slips_" + today + ".csv")
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(out)


if __name__ == "__main__":
    main()
