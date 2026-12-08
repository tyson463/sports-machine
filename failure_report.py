import csv
import glob

from score_picks import load_results, show


def num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def pick_prob(row):
    return num(row.get(str(row.get("pick")) + "_prob"))


def _ev(row):
    return num(row.get("ev"))


GROUPS = [
    ("Challenger agreed", lambda r: r.get("challenger_agrees") == "yes"),
    ("Challenger disagreed", lambda r: r.get("challenger_agrees") == "no"),
    ("No risk flags", lambda r: r.get("risk_level") == "none"),
    ("Risk flagged", lambda r: r.get("risk_level") in ("caution", "high")),
    ("Positive value", lambda r: _ev(r) is not None and _ev(r) > 0),
    ("No value", lambda r: _ev(r) is not None and _ev(r) <= 0),
    ("Draw risk low", lambda r: r.get("draw_risk") == "low"),
    ("Draw risk elevated or high",
     lambda r: r.get("draw_risk") in ("elevated", "high")),
    ("Pick probability 70%+",
     lambda r: pick_prob(r) is not None and pick_prob(r) >= 0.70),
    ("Pick probability under 70%",
     lambda r: pick_prob(r) is not None and pick_prob(r) < 0.70),
]


def reasons(row, outcome):
    found = []
    if outcome == "draw":
        found.append("Ended in a draw")
        if row.get("draw_risk") in ("elevated", "high"):
            found.append("Draw risk had been flagged")
    if row.get("challenger_agrees") == "no":
        found.append("Challenger had disagreed")
    if row.get("risk_level") in ("caution", "high"):
        found.append("Risk flagged: " + (row.get("risk_flags") or ""))
    ev = _ev(row)
    if ev is not None and ev <= 0:
        found.append("No value at the price")
    if row.get("confidence") == "low":
        found.append("Low confidence pick")
    if not found:
        if not row.get("risk_level"):
            found.append("Older pick, no extra checks to explain it")
        else:
            found.append("Passed every check: likely an upset, "
                         "not clearly a model error")
    return found


def report(settled, waiting):
    lines = ["# Failure analysis", ""]
    total = len(settled)
    lines.append("Settled picks: " + str(total) + " (waiting: "
                 + str(waiting) + ")")
    if not total:
        lines.append("No settled picks yet.")
        return lines

    wrong = [(r, o) for r, o in settled if r.get("pick") != o]
    lines.append("Right: " + str(total - len(wrong)) + ", wrong: "
                 + str(len(wrong)))
    if total < 100:
        lines.append("Small sample: treat every rate below as a hint, "
                     "not a result.")
    lines.append("")
    lines.append("Hit rate by check:")
    for name, test in GROUPS:
        group = [(r, o) for r, o in settled if test(r)]
        if group:
            hits = sum(1 for r, o in group if r.get("pick") == o)
            lines.append("- " + name + ": " + str(hits) + "/"
                         + str(len(group)) + " ("
                         + format(hits / len(group), ".0%") + ")")
    lines.append("")
    lines.append("Most recent wrong picks:")
    for r, o in wrong[-10:]:
        why = "; ".join(reasons(r, o))
        lines.append("- " + str(r.get("match_date")) + " "
                     + str(r.get("home")) + " v " + str(r.get("away"))
                     + ": picked " + str(r.get("pick")) + ", result "
                     + o + " (" + why + ")")
    lines.append("")
    lines.append("One loss does not prove the model is wrong, and one win "
                 "does not prove it is right.")
    return lines


def main():
    files = sorted(glob.glob("picks/picks_*.csv"))
    if not files:
        show(["No picks files found."])
        return
    rows = {}
    for path in files:
        with open(path, newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                key = (row["match_date"], row["home"], row["away"])
                rows[key] = row
    results = load_results()
    settled = []
    waiting = 0
    for key, row in rows.items():
        outcome = results.get(key)
        if outcome is None:
            waiting += 1
        else:
            settled.append((row, outcome))
    settled.sort(key=lambda item: item[0]["match_date"])
    show(report(settled, waiting))


if __name__ == "__main__":
    main()
