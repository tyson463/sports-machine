import csv
import glob
import os
from datetime import datetime, timedelta

from score_picks import load_results, show

WINDOW_DAYS = 3


def to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def main():
    today = datetime.now().date()
    start = (today - timedelta(days=WINDOW_DAYS)).isoformat()
    files = sorted(glob.glob(os.path.join("daily_three", "daily_three_*.csv")))
    lines = ["# Daily Three scorecard", ""]

    if not files:
        lines.append("No Daily Three files yet.")
        show(lines)
        return

    results = load_results()
    right = wrong = pending = 0
    profit = 0.0
    detail = []

    for path in files:
        day = os.path.basename(path)[len("daily_three_"):-len(".csv")]
        if day < start:
            continue
        with open(path, newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                key = (row["match_date"], row["home"], row["away"])
                outcome = results.get(key)
                label = (row["match_date"] + " " + row["home"] + " v "
                         + row["away"] + ": picked " + row["pick"])
                if outcome is None:
                    pending += 1
                    detail.append("- " + label + " (waiting for result)")
                    continue
                odds = to_float(row.get("odds"))
                if outcome == row["pick"]:
                    right += 1
                    if odds:
                        profit += odds - 1
                    detail.append("- " + label + " - right")
                else:
                    wrong += 1
                    profit -= 1
                    detail.append("- " + label + " - wrong (result: "
                                  + outcome + ")")

    settled = right + wrong
    lines.append("Last " + str(WINDOW_DAYS) + " days of Daily Three picks")
    lines.append("Right: " + str(right))
    lines.append("Wrong: " + str(wrong))
    lines.append("Waiting for results: " + str(pending))
    if settled:
        lines.append("Hit rate: " + format(right / settled, ".0%"))
        lines.append("Profit at 1 unit per pick: " + format(profit, "+.2f"))
    lines.append("")
    lines.extend(detail)
    show(lines)


if __name__ == "__main__":
    main()
