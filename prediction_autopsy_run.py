"""Run the Prediction Autopsy over archived picks and settled results."""

import csv
import glob
import os

from prediction_autopsy import format_autopsy, prediction_autopsy
from score_picks import load_results


def load_archived_picks(pattern="picks/picks_*.csv"):
    latest = {}
    for path in sorted(glob.glob(pattern)):
        with open(path, newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                key = (row.get("match_date"), row.get("home"), row.get("away"))
                latest[key] = row
    return list(latest.values())


def main():
    rows = load_archived_picks()
    results = load_results()
    report = format_autopsy(prediction_autopsy(rows, results))
    output = "\n".join(report)
    print(output)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(output + "\n")


if __name__ == "__main__":
    main()
