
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
    calibration = {
        i: {"predicted": 0.0, "actual": 0, "count": 0}
        for i in range(10)
    }
    book_total = 0
    book_correct = 0
    book_log_loss_sum = 0.0
    engine_correct_on_book = 0
    engine_log_loss_on_book = 0.0

    by_season = {}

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
        probabilities = prediction["probabilities"]

        for outcome in ("home", "draw", "away"):
            probability = probabilities[outcome]
            bucket_index = min(int(probability * 10), 9)

            calibration[bucket_index]["predicted"] += probability
            calibration[bucket_index]["count"] += 1

            if actual == outcome:
                calibration[bucket_index]["actual"] += 1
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

        season = match.get("season", "unknown")

        season_stats = by_season.setdefault(
            season,
            {
                "total": 0,
                "correct": 0,
                "log_loss": 0.0,
                "book_total": 0,
                "book_correct": 0,
                "book_log_loss": 0.0,
            }
        )

        season_stats["total"] += 1
        season_stats["log_loss"] += engine_loss

        if prediction["pick"] == actual:
            season_stats["correct"] += 1

        if match["odds"]:
            book_probs = odds_to_probs(match["odds"])
            book_pick = max(book_probs, key=book_probs.get)

            bookmaker_loss = -math.log(
                max(book_probs[actual], 1e-9)
            )

            book_total += 1
            book_log_loss_sum += bookmaker_loss
            engine_log_loss_on_book += engine_loss

            season_stats["book_total"] += 1
            season_stats["book_log_loss"] += bookmaker_loss

            if book_pick == actual:
                book_correct += 1
                season_stats["book_correct"] += 1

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
    lines.append("")
    lines.append("## Probability calibration")
    lines.append(
        "Each row compares predicted probability with actual outcome frequency."
    )

    for bucket_index in range(10):
        bucket = calibration[bucket_index]

        if bucket["count"] == 0:
            continue

        predicted_rate = bucket["predicted"] / bucket["count"]
        actual_rate = bucket["actual"] / bucket["count"]

        lower = bucket_index * 10
        upper = lower + 10

        lines.append(
            f"- {lower}-{upper}%: "
            f"Predicted {predicted_rate:.1%}, "
            f"Actual {actual_rate:.1%}, "
            f"Count {bucket['count']}"
        )
    lines.append("")
    lines.append("## Season-by-season performance")

    for season in sorted(by_season):
        stats = by_season[season]

        lines.append("")
        lines.append(f"### Season {season}")
        lines.append(f"- Matches predicted: {stats['total']}")
        lines.append(
            f"- Engine accuracy: "
            f"{stats['correct'] / stats['total']:.1%}"
        )
        lines.append(
            f"- Engine log loss: "
            f"{stats['log_loss'] / stats['total']:.3f}"
        )

        if stats["book_total"]:
            lines.append(
                f"- Matches with bookmaker odds: {stats['book_total']}"
            )
            lines.append(
                f"- Bookmaker accuracy: "
                f"{stats['book_correct'] / stats['book_total']:.1%}"
            )
            lines.append(
                f"- Bookmaker log loss: "
                f"{stats['book_log_loss'] / stats['book_total']:.3f}"
            )
        else:
            lines.append("- Bookmaker comparison: no odds found")

    if book_total:
        lines.append("")
        lines.append(
            f"## Overall bookmaker comparison ({book_total} matches)"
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
        
