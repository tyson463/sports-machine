import csv
import glob
import math
import os
from datetime import datetime

from elo import build_elo_ratings
from match_engine import analyze_match
from predictor import predict_match

MIN_GAMES = 3  # each team needs this many earlier games to be predicted


def parse_date(text):
    for fmt in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(text.strip(), fmt)
        except ValueError:
            continue
    return None


def read_odds(row):
    """Return (home, draw, away) decimal odds, or None if missing."""
    for prefix in ("B365", "Avg"):
        try:
            h = float(row[prefix + "H"])
            d = float(row[prefix + "D"])
            a = float(row[prefix + "A"])
        except (KeyError, TypeError, ValueError):
            continue
        if h > 1 and d > 1 and a > 1:
            return (h, d, a)
    return None


def odds_to_probs(odds):
    """Turn odds into probabilities, removing the bookmaker's margin."""
    raw = [1 / o for o in odds]
    total = sum(raw)
    return {
        "home": raw[0] / total,
        "draw": raw[1] / total,
        "away": raw[2] / total,
    }


def load_matches():
    matches = []

    for path in sorted(glob.glob("data/*.csv")):
        with open(path, newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                date = parse_date(row.get("Date") or "")
                home = (row.get("HomeTeam") or "").strip()
                away = (row.get("AwayTeam") or "").strip()

                try:
                    home_goals = int(row["FTHG"])
                    away_goals = int(row["FTAG"])
                except (KeyError, TypeError, ValueError):
                    continue

                if date is None or not home or not away:
                    continue

                if home_goals > away_goals:
                    result = "home"
                elif home_goals == away_goals:
                    result = "draw"
                else:
                    result = "away"

                matches.append({
                    "date": date,
                    "home_team": home,
                    "away_team": away,
                    "home_goals": home_goals,
                    "away_goals": away_goals,
                    "status": "completed",
                    "kickoff": date.strftime("%Y-%m-%dT15:00:00+00:00"),
                    "result": result,
                    "odds": read_odds(row),
                })

    matches.sort(key=lambda m: m["date"])
    return matches


def main():
    matches = load_matches()

    if not matches:
        print("No match data found in the data folder.")
        return

    total = 0
    correct = 0
    home_baseline_correct = 0
    log_loss_sum = 0.0
    by_confidence = {}

    book_total = 0
    book_correct = 0
    book_log_loss_sum = 0.0
    engine_correct_on_book = 0
    engine_log_loss_on_book = 0.0

    for match in matches:
        history = [m for m in matches if m["date"] < match["date"]]

        ratings = build_elo_ratings(history)

        report = analyze_match(
            history,
            match["home_team"],
            match["away_team"],
            match["kickoff"],
            ratings,
            [],
            [],
        )

        if (
            report["home_form"]["matches"] < MIN_GAMES
            or report["away_form"]["matches"] < MIN_GAMES
        ):
            continue

        prediction = predict_match(report)
        actual = match["result"]
        chance = prediction["probabilities"][actual]
        engine_loss = -math.log(max(chance, 1e-9))

        total += 1
        log_loss_sum += engine_loss

        if prediction["pick"] == actual:
            correct += 1

        if actual == "home":
            home_baseline_correct += 1

        bucket = by_confidence.setdefault(
            prediction["confidence"], {"n": 0, "right": 0}
        )
        bucket["n"] += 1
        if prediction["pick"] == actual:
            bucket["right"] += 1

        if match["odds"]:
            book_probs = odds_to_probs(match["odds"])
            book_pick = max(book_probs, key=book_probs.get)

            book_total += 1
            book_log_loss_sum += -math.log(max(book_probs[actual], 1e-9))
            engine_log_loss_on_book += engine_loss

            if book_pick == actual:
                book_correct += 1
            if prediction["pick"] == actual:
                engine_correct_on_book += 1

    lines = [
        "# Sports Machine backtest",
        "",
        f"Matches loaded: {len(matches)}",
        f"Matches predicted: {total}",
    ]

    if total:
        lines.append(f"Engine accuracy: {correct / total:.1%}")
        lines.append(
            f"Always-pick-home baseline: {home_baseline_correct / total:.1%}"
        )
        lines.append(
            f"Log loss (lower is better): {log_loss_sum / total:.3f}"
        )
        lines.append("")
        lines.append("Accuracy by confidence:")
        for level in ("high", "medium", "low"):
            bucket = by_confidence.get(level)
            if bucket:
                lines.append(
                    f"- {level}: {bucket['right'] / bucket['n']:.1%} "
                    f"({bucket['n']} matches)"
                )

    if book_total:
        lines.append("")
        lines.append(f"Bookmaker comparison ({book_total} matches with odds):")
        lines.append(
            f"- Engine accuracy: {engine_correct_on_book / book_total:.1%}"
        )
        lines.append(f"- Bookmaker accuracy: {book_correct / book_total:.1%}")
        lines.append(
            f"- Engine log loss: {engine_log_loss_on_book / book_total:.3f}"
        )
        lines.append(
            f"- Bookmaker log loss: {book_log_loss_sum / book_total:.3f}"
        )
    else:
        lines.append("")
        lines.append("Bookmaker comparison: no odds found in the data.")

    report_text = "\n".join(lines)
    print(report_text)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(report_text + "\n")


if __name__ == "__main__":
    main()
