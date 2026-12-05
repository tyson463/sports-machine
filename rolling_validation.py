import math
import random

from historical_data import load_matches
from elo import build_elo_ratings
from match_engine import analyze_match
from predictor import predict_match


MIN_GAMES = 3
BOOTSTRAP_ITERATIONS = 2000

SEASONS = ["2223", "2324", "2425", "2526"]


def odds_to_probs(odds):
    raw = [1 / odd for odd in odds]
    total = sum(raw)

    return {
        "home": raw[0] / total,
        "draw": raw[1] / total,
        "away": raw[2] / total,
    }


def apply_temperature(probabilities, temperature):
    adjusted = {
        outcome: max(probabilities[outcome], 1e-9)
        ** (1 / temperature)
        for outcome in ("home", "draw", "away")
    }

    total = sum(adjusted.values())

    return {
        outcome: value / total
        for outcome, value in adjusted.items()
    }


def log_loss(records, probability_key, temperature=1.0):
    if not records:
        raise ValueError("Cannot calculate log loss on empty records.")

    total = 0.0

    for record in records:
        probabilities = record[probability_key]

        if temperature != 1.0:
            probabilities = apply_temperature(
                probabilities,
                temperature
            )

        total -= math.log(
            max(probabilities[record["actual"]], 1e-9)
        )

    return total / len(records)


def select_temperature(records):
    if not records:
        raise ValueError("No training records available.")

    best_temperature = 1.0
    best_loss = float("inf")

    for step in range(50, 201, 5):
        temperature = step / 100

        loss = log_loss(
            records,
            "engine_probabilities",
            temperature
        )

        if loss < best_loss:
            best_loss = loss
            best_temperature = temperature

    return best_temperature, best_loss


def bootstrap_difference(
    records,
    first_key,
    second_key,
    temperature=1.0,
    iterations=BOOTSTRAP_ITERATIONS,
    seed=42
):
    """
    Positive difference means the first system has lower log loss.
    """
    if not records:
        raise ValueError("No comparison records available.")

    differences = []

    for record in records:
        actual = record["actual"]

        first_probs = record[first_key]

        if temperature != 1.0 and first_key == "calibrated_probabilities":
            first_probs = apply_temperature(
                first_probs,
                temperature
            )

        first_loss = -math.log(
            max(first_probs[actual], 1e-9)
        )

        second_loss = -math.log(
            max(record[second_key][actual], 1e-9)
        )

        differences.append(second_loss - first_loss)

    observed = sum(differences) / len(differences)

    rng = random.Random(seed)
    samples = []

    for _ in range(iterations):
        sample = [
            differences[rng.randrange(len(differences))]
            for _ in differences
        ]

        samples.append(sum(sample) / len(sample))

    samples.sort()

    lower = samples[int(0.025 * (iterations - 1))]
    upper = samples[int(0.975 * (iterations - 1))]

    return observed, lower, upper


def build_predictions(matches):
    records = []

    for index, match in enumerate(matches, start=1):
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

        bookmaker_probabilities = (
            odds_to_probs(match["odds"])
            if match.get("odds")
            else None
        )

        records.append({
            "season": match.get("season", "unknown"),
            "actual": match["result"],
            "engine_probabilities": prediction["probabilities"],
            "bookmaker_probabilities": bookmaker_probabilities,
        })

        if index % 250 == 0:
            print(f"Processed {index}/{len(matches)} matches")

    return records


def main():
    matches = load_matches()

    if not matches:
        print("No historical matches found.")
        return

    print("Building historical predictions...")
    records = build_predictions(matches)

    print(f"Predictions available: {len(records)}")

    print("\nROLLING-SEASON VALIDATION")
    print("=" * 55)

    for test_season in SEASONS:
        training_records = [
            record for record in records
            if record["season"] < test_season
        ]

        test_records = [
            record for record in records
            if record["season"] == test_season
        ]

        comparison_records = [
            record for record in test_records
            if record["bookmaker_probabilities"] is not None
        ]

        if not training_records or not comparison_records:
            print(f"\nSeason {test_season}: insufficient data")
            continue

        temperature, training_loss = select_temperature(
            training_records
        )

        raw_loss = log_loss(
            comparison_records,
            "engine_probabilities"
        )

        calibrated_loss = log_loss(
            comparison_records,
            "engine_probabilities",
            temperature
        )

        bookmaker_loss = log_loss(
            comparison_records,
            "bookmaker_probabilities"
        )

        calibrated_records = []

        for record in comparison_records:
            calibrated_records.append({
                **record,
                "calibrated_probabilities": apply_temperature(
                    record["engine_probabilities"],
                    temperature
                ),
            })

        print(f"\nSEASON {test_season}")
        print("-" * 40)
        print(f"Training matches: {len(training_records)}")
        print(f"Test matches: {len(comparison_records)}")
        print(f"Selected temperature: {temperature:.2f}")
        print(f"Training log loss: {training_loss:.3f}")
        print(f"Original engine: {raw_loss:.3f}")
        print(f"Calibrated engine: {calibrated_loss:.3f}")
        print(f"Bookmaker: {bookmaker_loss:.3f}")

        comparisons = [
            (
                "Calibrated vs original",
                "calibrated_probabilities",
                "engine_probabilities",
            ),
            (
                "Calibrated vs bookmaker",
                "calibrated_probabilities",
                "bookmaker_probabilities",
            ),
        ]

        for number, (label, first, second) in enumerate(
            comparisons,
            start=1
        ):
            difference, lower, upper = bootstrap_difference(
                calibrated_records,
                first,
                second,
                seed=100 + number,
            )

            print(f"\n{label}")
            print(f"Average advantage: {difference:+.4f}")
            print(
                f"95% confidence interval: "
                f"[{lower:+.4f}, {upper:+.4f}]"
            )

            if lower > 0:
                print("Result: evidence supports calibrated engine.")
            elif upper < 0:
                print("Result: evidence supports the comparison system.")
            else:
                print("Result: inconclusive.")

    print("\nRolling validation complete.")


if __name__ == "__main__":
    main()
