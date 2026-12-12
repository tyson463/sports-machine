import csv
import glob
import io
import json
import os
import sqlite3
from pathlib import Path
from datetime import datetime, timedelta

from fixture_identity import fixture_identity
from picks_data import parse_date, read_text
from picks_extra import load_extra_results
from picks_helpers import side_name

WINDOW_DAYS = 3
TOP_COUNT = 20


def load_results(tracker_db=None):
    """Load CSV and tracked results, quarantining disputed fixture identities.

    The tracker database is read only and is never created by a reporting run.
    """
    results = {}
    conflicted = set()

    def add_result(key, outcome):
        try:
            identity = fixture_identity(*key)
        except (TypeError, ValueError):
            return
        if identity in conflicted:
            return
        previous = results.get(identity)
        if previous is not None and previous != outcome:
            results.pop(identity, None)
            conflicted.add(identity)
            return
        results[identity] = outcome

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
            if date is None or not home or not away or hg < 0 or ag < 0:
                continue
            outcome = "home" if hg > ag else "draw" if hg == ag else "away"
            add_result((date.strftime("%Y-%m-%d"), home, away), outcome)

    for key, outcome in load_extra_results().items():
        add_result(key, outcome)

    tracker_db = tracker_db or os.environ.get(
        "SPORTS_MACHINE_RESULTS_DB", "sports_machine_results.sqlite3"
    )
    if os.path.isfile(tracker_db):
        # Read directly rather than calling result_status(), whose public
        # helper initializes the schema when used with a new writable DB.
        uri = Path(tracker_db).resolve().as_uri() + "?mode=ro"
        connection = sqlite3.connect(uri, uri=True)
        try:
            rows = connection.execute(
                """SELECT fixture_key, outcome, home_goals, away_goals
                   FROM result_observations ORDER BY observed_at, id"""
            ).fetchall()
        except sqlite3.Error as error:
            raise RuntimeError(
                f"Unable to read results tracker database {tracker_db!r}: {error}"
            ) from error
        finally:
            connection.close()

        tracked = {}
        for fixture_key, outcome, home_goals, away_goals in rows:
            try:
                identity = fixture_identity(*json.loads(fixture_key))
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
            item = tracked.setdefault(identity, {"outcomes": set(), "scores": set()})
            item["outcomes"].add(outcome)
            if home_goals is not None and away_goals is not None:
                item["scores"].add((home_goals, away_goals))

        for identity, item in tracked.items():
            if len(item["outcomes"]) != 1 or len(item["scores"]) > 1:
                results.pop(identity, None)
                conflicted.add(identity)
                continue
            add_result(identity, next(iter(item["outcomes"])))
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
                try:
                    key = fixture_identity(row["match_date"], row["home"], row["away"])
                except (KeyError, TypeError, ValueError):
                    continue
                latest[key] = row

    results = load_results()
    scored = []
    pending = 0
    window_total = 0

    for key, row in latest.items():
        match_day = datetime.strptime(key[0], "%Y-%m-%d").date()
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
    lines.extend([
        f"Run date: {today:%d/%m/%Y}",
        f"Matches from {first_day:%d/%m} to {last_day:%d/%m}",
        "Each match uses its latest pick.",
        "",
        f"Picked in this window: {window_total}",
        f"Scored: {len(scored)}",
        f"Result not found or disputed: {pending}",
    ])

    if scored:
        right = sum(1 for r in scored if r["hit"])
        lines.extend([
            f"Correct: {right} of {len(scored)}",
            f"Accuracy: {right / len(scored):.1%}",
        ])
        top = scored[:TOP_COUNT]
        top_right = sum(1 for r in top if r["hit"])
        lines.extend(["", f"Strongest {TOP_COUNT}: {top_right} correct of {len(top)}", "", "By confidence:"])
        for level in ("high", "medium", "low"):
            group = [r for r in scored if r["confidence"] == level]
            if group:
                won = sum(1 for r in group if r["hit"])
                lines.append(f"- {level}: {won} of {len(group)} ({won / len(group):.1%})")

        blend_rows = [r for r in scored if r["blend"]]
        if blend_rows:
            engine_right = sum(1 for r in blend_rows if r["hit"])
            blend_right = sum(1 for r in blend_rows if r["blend"] == r["actual"])
            count = len(blend_rows)
            lines.extend([
                "",
                "Engine pick vs odds-assisted pick (same matches):",
                f"- Engine: {engine_right} of {count} ({engine_right / count:.1%})",
                f"- Odds-assisted: {blend_right} of {count} ({blend_right / count:.1%})",
            ])

        lines.extend(["", "Every match, strongest picks first:"])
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
