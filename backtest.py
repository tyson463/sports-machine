
import math
import os

from historical_data import load_matches, parse_date
from elo import build_elo_ratings
from match_engine import analyze_match
from predictor import predict_match

MIN_GAMES = 3


def odds_to_probs(odds):
    """Turn odds into probabilities, removing bookmaker margin."""
    raw = [1 / odd for odd in odds]
    total = sum(raw)

    return {
        "home": raw[0] / total,
        "draw": raw[1] / total,
        "away": raw[2] / total,
    }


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
        history = [
            item for item in matches
            if item["date"] < match["date"]
        ]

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
            prediction["confidence"],
            {"n": 0, "right": 0}
        )

        bucket["n"] += 1

        if prediction["pick"] == actual:
            bucket["right"] += 1

        if match["odds"]:
            book_probs = odds_to_probs(match["odds"])
            book_pick = max(book_probs, key=book_probs.get)

            book_total += 1
            book_log_loss_sum += -math.log(
                max(book_probs[actual], 1e-9)
            )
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
            f"Always-pick-home baseline: "
            f"{home_baseline_correct / total:.1%}"
        )
        lines.append(
            f"Log loss (lower is better): "
            f"{log_loss_sum / total:.3f}"
        )

        lines.append("")
        lines.append("Accuracy by confidence:")

        for level in ("high", "medium", "low"):
            bucket = by_confidence.get(level)

            if bucket:
                lines.append(
                    f"- {level}: "
                    f"{bucket['right'] / bucket['n']:.1%} "
                    f"({bucket['n']} matches)"
                )

    if book_total:
        lines.append("")
        lines.append(
            f"Bookmaker comparison ({book_total} matches with odds):"
        )
        lines.append(
            f"- Engine accuracy: "
            f"{engine_correct_on_book / book_total:.1%}"
        )
        lines.append(
            f"- Bookmaker accuracy: {book_correct / book_total:.1%}"
        )
        lines.append(
            f"- Engine log loss: "
            f"{engine_log_loss_on_book / book_total:.3f}"
        )
        lines.append(
            f"- Bookmaker log loss: "
            f"{book_log_loss_sum / book_total:.3f}"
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
    
