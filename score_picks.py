import csv
import glob
import io
import os
from datetime import datetime, timedelta

from picks_data import parse_date, read_text
from picks_extra import load_extra_results
from picks_helpers import side_name

WINDOW_DAYS = 3
TOP_COUNT = 20


def load_results():
    results = {}
    for path in glob.glob("leagues/*/data/*.csv"):
        text = read_text(path)
        for row in csv.DictReader(io.StringIO(text, newline="")):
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

    results.update(load_extra_results())
    return results


def show(lines):
    text = "\n".join(lines)
    print(text)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")


def main():
    today = datetime.now().date()
    files = sorted(glob.glob("picks/picks_*.csv"))

    lines = ["# Sports Machine scorecard", ""]

    if not files:
        lines.append("No picks files found.")
        show(lines)
        return

    name = os.path.basename(files[0])
    try:
        first_pick_day = datetime.strptime(name[6:16], "%Y-%m-%d").date()
    except ValueError:
        first_pick_day = today

    start = first_pick_day + timedelta(days=WINDOW_DAYS)
    if today < start:
        lines.append(f"Scorecard starts on {start:%d/%m/%Y}.")
        lines.append("It needs three days of picks first.")
        show(lines)
        return

    first_day = today - timedelta(days=WINDOW_DAYS)
    last_day = today - timedelta(days=1)

    latest = {}
    for path in files:
        with open(path, newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                key = (row["match_date"], row["home"], row["away"])
                latest[key] = row

    results = load_results()

    scored = []
    pending = 0
    window_total = 0

    for key, row in latest.items():
        match_day = datetime.strptime(row["match_date"], "%Y-%m-%d").date()
        if not (first_day <= match_day <= last_day):
            continue

        window_total += 1
        actual = results.get(key)
        if actual is None:
            pending += 1
            continue

        scored.append({
            "day": match_day,
            "home": row["home"],
            "away": row["away"],
            "pick": row["pick"],
            "confidence": row["confidence"],
            "top": float(row[row["pick"] + "_prob"]),
            "actual": actual,
            "hit": row["pick"] == actual,
            "blend": (row.get("blend_pick") or "").strip(),
        })

    scored.sort(key=lambda r: r["top"], reverse=True)

    lines.append(f"Run date: {today:%d/%m/%Y}")
    lines.append(f"Matches from {first_day:%d/%m} to {last_day:%d/%m}")
    lines.append("Each match uses its latest pick.")
    lines.append("")
    lines.append(f"Picked in this window: {window_total}")
    lines.append(f"Scored: {len(scored)}")
    lines.append(f"Result not found yet: {pending}")

    if scored:
        right = sum(1 for r in scored if r["hit"])
        lines.append(f"Correct: {right} of {len(scored)}")
        lines.append(f"Accuracy: {right / len(scored):.1%}")

        top = scored[:TOP_COUNT]
        top_right = sum(1 for r in top if r["hit"])
        lines.append("")
        lines.append(
            f"Strongest {TOP_COUNT}: {top_right} correct of {len(top)}"
        )

        lines.append("")
        lines.append("By confidence:")
        for level in ("high", "medium", "low"):
            group = [r for r in scored if r["confidence"] == level]
            if group:
                won = sum(1 for r in group if r["hit"])
                lines.append(
                    f"- {level}: {won} of {len(group)} "
                    f"({won / len(group):.1%})"
                )

        blend_rows = [r for r in scored if r["blend"]]
        if blend_rows:
            engine_right = sum(1 for r in blend_rows if r["hit"])
            blend_right = sum(
                1 for r in blend_rows if r["blend"] == r["actual"]
            )
            count = len(blend_rows)
            lines.append("")
            lines.append("Engine pick vs odds-assisted pick (same matches):")
            lines.append(
                f"- Engine: {engine_right} of {count} "
                f"({engine_right / count:.1%})"
            )
            lines.append(
                f"- Odds-assisted: {blend_right} of {count} "
                f"({blend_right / count:.1%})"
            )

        lines.append("")
        lines.append("Every match, strongest picks first:")
        for r in scored:
            verdict = "right" if r["hit"] else "wrong"
            picked = side_name(r["pick"], r["home"], r["away"])
            result = side_name(r["actual"], r["home"], r["away"])
            lines.append(
                f"- {r['day']:%d/%m} {r['home']} v {r['away']}: "
                f"picked {picked} {r['top']:.0%} [{r['confidence']}] - "
                f"{verdict} (result: {result})"
            )

    show(lines)


if __name__ == "__main__":
    main()

# END OF FILE
