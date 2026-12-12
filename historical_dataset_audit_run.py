"""Audit local archived picks and result files; no database writes or API calls."""
import csv
import glob
import os

from historical_dataset_audit import audit_historical_dataset, format_audit
from score_picks import load_results


def load_pick_rows(pattern="picks/picks_*.csv"):
    rows = []
    for path in sorted(glob.glob(pattern)):
        with open(path, newline="", encoding="utf-8") as handle:
            rows.extend(csv.DictReader(handle))
    return rows


def main():
    report = audit_historical_dataset(load_pick_rows(), load_results())
    output = "\n".join(format_audit(report))
    print(output)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(output + "\n")


if __name__ == "__main__":
    main()
