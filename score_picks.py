import csv
import glob
import os

from picks_data import parse_date


def load_results():
    results = {}
    for path in glob.glob("leagues/*/data/*.csv"):
        with open(path, newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                date = parse_date(row.get("Date") or "")
                home = (row.get("HomeTeam") or "").strip()
                away = (row.get("AwayTeam") or "").strip()
                try:
                    hg = int(row["FTHG"])
                    ag = int(row["FTAG"])
                except (KeyError, TypeError, ValueError):
                    continue
                if date is None or not home or not away:
                    continue
                if hg > ag:
                    outcome = "home"
                elif hg == ag:
                    outcome = "draw"
                else:
                    outcome = "away"
                key = (date.strftime("%Y-%m-%d"), home, away)
                results[key] = outcome
    return results


def main():
    results = load_results()
    files = sorted(glob.glob("picks/picks_*.csv"))

    lines = ["# Sports Machine scorecard", ""]
    lines.append("Each match is scored once, using its latest pick.")
    lines.append("")

    if not files:
        lines.append("No picks files found.")

    latest_file = {}
    for path in files:
        with open(path, newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                key = (row["match_date"], row["home"], row["away"])
                latest_file[key] = path

    by_conf = {}
    total = 0
    total_right = 0

    for path in files:
        with open(path, newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))

        scored = 0
        right = 0
        pending = 0
        top_scored = 0
        top_right = 0

        for index, row in enumerate(rows):
            key = (row["match_date"], row["home"], row["away"])
            if latest_file.get(key) != path:
                continue

            actual = results.get(key)
            if actual is None:
                pending += 1
                continue

            hit = 1 if actual == row["pick"] else 0
            scored += 1
            right += hit
            if index < 20:
                top_scored += 1
                top_right += hit

            bucket = by_conf.setdefault(row["confidence"], [0, 0])
            bucket[0] += 1
            bucket[1] += hit

        lines.append(os.path.basename(path))
        lines.append(f"- Scored: {scored}, correct: {right}")
        if scored:
            lines.append(f"- Accuracy: {right / scored:.1%}")
        lines.append(
            f"- Strongest 20: {top_right} correct of {top_scored} scored"
        )
        lines.append(f"- Not played or not found yet: {pending}")
        lines.append("")

        total += scored
        total_right += right

    if total:
        lines.append(
            f"All picks so far: {total_right} correct of {total} "
            f"({total_right / total:.1%})"
        )
        lines.append("")
        lines.append("By confidence:")
        for level in ("high", "medium", "low"):
            bucket = by_conf.get(level)
            if bucket:
                lines.append(
                    f"- {level}: {bucket[1]} of {bucket[0]} "
                    f"({bucket[1] / bucket[0]:.1%})"
                )

    text = "\n".join(lines)
    print(text)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")


if __name__ == "__main__":
    main()

# END OF FILE
