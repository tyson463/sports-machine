import math
import os
import random

from historical_data import load_matches, parse_date
from elo import build_elo_ratings
from match_engine import analyze_match
from predictor import predict_match


MIN_GAMES = 3
BOOTSTRAP_ITERATIONS = 2000


def odds_to_probs(odds):
    """Convert odds into probabilities, removing bookmaker margin."""
    raw = [1 / odd for odd in odds]
    total = sum(raw)

    return {
        "home": raw[0] / total,
        "draw": raw[1] / total,
        "away": raw[2] / total,
    }


def apply_temperature(probabilities, temperature):
    adjusted = {
        outcome: max(probabilities[outcome], 1e-9) ** (1 / temperature)
        for outcome in ("home", "draw", "away")
    }

    total = sum(adjusted.values())

    return {
        outcome: value / total
        for outcome, value in adjusted.items()
    }


def calculate_log_loss(records, temperature):
    if not records or temperature <= 0:
        raise ValueError(
            "Records must not be empty and temperature must be positive."
        )

    total_loss = 0.0

    for record in records:
        probabilities = apply_temperature(
            record["probabilities"],
            temperature
        )

        actual_probability = probabilities[record["actual"]]
        total_loss -= math.log(max(actual_probability, 1e-9))

    return total_loss / len(records)


def calculate_probability_log_loss(records, probability_key):
    if not records:
        raise ValueError("Records must not be empty.")

    total_loss = 0.0

    for record in records:
        probability = record[probability_key][record["actual"]]
        total_loss -= math.log(max(probability, 1e-9))

    return total_loss / len(records)


def bootstrap_calibration_improvement(
    records,
    temperature,
    iterations=BOOTSTRAP_ITERATIONS,
    seed=42
):
    if not records:
        raise ValueError("Records must not be empty.")

    rng = random.Random(seed)
    improvements = []

    for record in records:
        actual = record["actual"]

        raw_probability = max(
            record["probabilities"][actual],
            1e-9
        )

        calibrated = apply_temperature(
            record["probabilities"],
            temperature
        )

        calibrated_probability = max(
            calibrated[actual],
            1e-9
        )

        raw_loss = -math.log(raw_probability)
        calibrated_loss = -math.log(calibrated_probability)

        improvements.append(raw_loss - calibrated_loss)

    observed_improvement = sum(improvements) / len(improvements)

    bootstrap_means = []

    for _ in range(iterations):
        sample = [
            improvements[rng.randrange(len(improvements))]
            for _ in improvements
        ]

        bootstrap_means.append(sum(sample) / len(sample))

    bootstrap_means.sort()

    lower_index = int(0.025 * (iterations - 1))
    upper_index = int(0.975 * (iterations - 1))

    return (
        observed_improvement,
        bootstrap_means[lower_index],
        bootstrap_means[upper_index],
    )


def bootstrap_log_loss_difference(
    records,
    first_key,
    second_key,
    iterations=BOOTSTRAP_ITERATIONS,
    seed=42
):
    """
    Positive result means the first system has lower log loss.
    """
    if not records:
        raise ValueError("Records must not be empty.")

    rng = random.Random(seed)
    differences = []

    for record in records:
        actual = record["actual"]

        first_loss = -math.log(
            max(record[first_key][actual], 1e-9)
        )

        second_loss = -math.log(
            max(record[second_key][actual], 1e-9)
        )

        differences.append(second_loss - first_loss)

    observed_difference = sum(differences) / len(differences)

    bootstrap_means = []

    for _ in range(iterations):
        sample = [
            differences[rng.randrange(len(differences))]
            for _ in differences
        ]

        bootstrap_means.append(sum(sample) / len(sample))

    bootstrap_means.sort()

    lower_index = int(0.025 * (iterations - 1))
    upper_index = int(0.975 * (iterations - 1))

    return (
        observed_difference,
        bootstrap_means[lower_index],
        bootstrap_means[upper_index],
    )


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
    prediction_records = []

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

        bookmaker_probabilities = (
            odds_to_probs(match["odds"])
            if match.get("odds")
            else None
        )

        prediction_records.append({
            "season": match.get("season", "unknown"),
            "probabilities": probabilities,
            "actual": actual,
            "bookmaker_probabilities": bookmaker_probabilities,
        })

        for outcome in ("home", "draw", "away"):
            probability = probabilities[outcome]
            bucket_index = min(int(probability * 10), 9)

            calibration[bucket_index]["predicted"] += probability
            calibration[bucket_index]["count"] += 1

            if actual == outcome:
                calibration[bucket_index]["actual"] += 1

        engine_loss = -math.log(
            max(probabilities[actual], 1e-9)
        )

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

        if bookmaker_probabilities:
            book_pick = max(
                bookmaker_probabilities,
                key=bookmaker_probabilities.get
            )

            bookmaker_loss = -math.log(
                max(bookmaker_probabilities[actual], 1e-9)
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

    # Separate earlier seasons from the untouched 2025-26 holdout.
    training_records = [
        record for record in prediction_records
        if record["season"] != "2526"
    ]

    test_records = [
        record for record in prediction_records
        if record["season"] == "2526"
    ]

    best_temperature = None
    best_training_loss = float("inf")

    # Fit temperature using training seasons only.
    if training_records:
        for step in range(50, 201, 5):
            temperature = step / 100

            loss = calculate_log_loss(
                training_records,
                temperature
            )

            if loss < best_training_loss:
                best_training_loss = loss
                best_temperature = temperature

    raw_test_loss = None
    calibrated_test_loss = None
    bootstrap_result = None

    comparison_records = []

    if (
        training_records
        and test_records
        and best_temperature is not None
    ):
        raw_test_loss = calculate_log_loss(
            test_records,
            1.0
        )

        calibrated_test_loss = calculate_log_loss(
            test_records,
            best_temperature
        )

        # Keep only holdout matches with bookmaker odds.
        # All three systems will be compared on this exact same sample.
        for record in test_records:
            bookmaker_probabilities = record["bookmaker_probabilities"]

            if bookmaker_probabilities is None:
                continue

            comparison_records.append({
                "actual": record["actual"],
                "raw_probabilities": record["probabilities"],
                "calibrated_probabilities": apply_temperature(
                    record["probabilities"],
                    best_temperature
                ),
                "bookmaker_probabilities": bookmaker_probabilities,
            })

        bootstrap_result = bootstrap_calibration_improvement(
            test_records,
            best_temperature
        )

    lines = [
        "# Sports Machine backtest",
        "",
        f"Matches loaded: {len(matches)}",
        f"Matches predicted: {total}",
        "",
        "## Temporal temperature calibration",
        f"- Training predictions: {len(training_records)}",
        f"- Holdout predictions (2025-26): {len(test_records)}",
    ]

    if best_temperature is not None:
        lines.extend([
            f"- Selected temperature: {best_temperature:.2f}",
            f"- Training log loss: {best_training_loss:.3f}",
            f"- Holdout raw log loss: {raw_test_loss:.3f}",
            f"- Holdout calibrated log loss: {calibrated_test_loss:.3f}",
        ])
    else:
        lines.append("- Calibration: insufficient data")

    if bootstrap_result is not None:
        observed, lower, upper = bootstrap_result

        lines.extend([
            "",
            "## Paired bootstrap validation",
            f"- Bootstrap iterations: {BOOTSTRAP_ITERATIONS}",
            f"- Average log-loss improvement: {observed:.4f}",
            f"- 95% confidence interval: [{lower:.4f}, {upper:.4f}]",
        ])

        if lower > 0:
            lines.append(
                "- Result: interval is above zero; evidence of improvement."
            )
        elif upper < 0:
            lines.append(
                "- Result: interval is below zero; evidence of worse performance."
            )
        else:
            lines.append(
                "- Result: interval includes zero; improvement is inconclusive."
            )

    # Three-way comparison on identical holdout matches.
    lines.extend([
        "",
        "## Three-way holdout comparison",
    ])

    if comparison_records:
        lines.extend([
            f"- Matches compared: {len(comparison_records)}",
            f"- Original engine log loss: "
            f"{calculate_probability_log_loss(comparison_records, 'raw_probabilities'):.3f}",
            f"- Calibrated engine log loss: "
            f"{calculate_probability_log_loss(comparison_records, 'calibrated_probabilities'):.3f}",
            f"- Bookmaker log loss: "
            f"{calculate_probability_log_loss(comparison_records, 'bookmaker_probabilities'):.3f}",
            "",
            "Positive advantage means the first system has lower log loss.",
        ])

        comparisons = [
            (
                "Original engine vs bookmaker",
                "raw_probabilities",
                "bookmaker_probabilities",
                43,
            ),
            (
                "Calibrated engine vs bookmaker",
                "calibrated_probabilities",
                "bookmaker_probabilities",
                44,
            ),
            (
                "Calibrated engine vs original engine",
                "calibrated_probabilities",
                "raw_probabilities",
                45,
            ),
        ]

        for label, first_key, second_key, seed in comparisons:
            difference, lower, upper = bootstrap_log_loss_difference(
                comparison_records,
                first_key,
                second_key,
                seed=seed,
            )

            lines.extend([
                "",
                f"### {label}",
                f"- Average log-loss advantage: {difference:+.4f}",
                f"- 95% confidence interval: [{lower:+.4f}, {upper:+.4f}]",
            ])

            if lower > 0:
                lines.append(
                    "- Result: evidence supports the first system."
                )
            elif upper < 0:
                lines.append(
                    "- Result: evidence supports the second system."
                )
            else:
                lines.append(
                    "- Result: difference is inconclusive."
                )

    else:
        lines.append(
            "- Insufficient holdout matches with bookmaker odds."
        )

    if total:
        lines.extend([
            "",
            f"Engine accuracy: {correct / total:.1%}",
            f"Always-pick-home baseline: "
            f"{home_baseline_correct / total:.1%}",
            f"Log loss (lower is better): {log_loss_sum / total:.3f}",
            "",
            "Accuracy by confidence:",
        ])

        for level in ("high", "medium", "low"):
            bucket = by_confidence.get(level)

            if bucket:
                lines.append(
                    f"- {level}: "
                    f"{bucket['right'] / bucket['n']:.1%} "
                    f"({bucket['n']} matches)"
                )

    lines.extend([
        "",
        "## Probability calibration",
        "Each row compares predicted probability with actual outcome frequency.",
    ])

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

    lines.extend([
        "",
        "## Season-by-season performance",
    ])

    for season in sorted(by_season):
        stats = by_season[season]

        lines.extend([
            "",
            f"### Season {season}",
            f"- Matches predicted: {stats['total']}",
            f"- Engine accuracy: "
            f"{stats['correct'] / stats['total']:.1%}",
            f"- Engine log loss: "
            f"{stats['log_loss'] / stats['total']:.3f}",
        ])

        if stats["book_total"]:
            lines.extend([
                f"- Matches with bookmaker odds: {stats['book_total']}",
                f"- Bookmaker accuracy: "
                f"{stats['book_correct'] / stats['book_total']:.1%}",
                f"- Bookmaker log loss: "
                f"{stats['book_log_loss'] / stats['book_total']:.3f}",
            ])
        else:
            lines.append("- Bookmaker comparison: no odds found")

    if book_total:
        lines.extend([
            "",
            f"## Overall bookmaker comparison ({book_total} matches)",
            f"- Engine accuracy: "
            f"{engine_correct_on_book / book_total:.1%}",
            f"- Bookmaker accuracy: {book_correct / book_total:.1%}",
            f"- Engine log loss: "
            f"{engine_log_loss_on_book / book_total:.3f}",
            f"- Bookmaker log loss: "
            f"{book_log_loss_sum / book_total:.3f}",
        ])
    else:
        lines.extend([
            "",
            "Bookmaker comparison: no odds found in the data.",
        ])

    report_text = "\n".join(lines)
    print(report_text)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")

    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(report_text + "\n")


if __name__ == "__main__":
    main()
    
