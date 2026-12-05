
import math
import random
from collections import defaultdict

from historical_data import load_matches
from elo import build_elo_ratings
from match_engine import analyze_match
from predictor import predict_match


MIN_GAMES = 3
BOOTSTRAP_ITERATIONS = 2000

SEASONS = ["2223", "2324", "2425", "2526"]
OUTCOMES = ("home", "draw", "away")


def normalize_probabilities(probabilities):
    """Validate and normalize a three-outcome probability dictionary."""
    values = {}

    for outcome in OUTCOMES:
        value = float(probabilities[outcome])

        if not math.isfinite(value) or value < 0:
            raise ValueError(
                f"Invalid probability for {outcome}: {value}"
            )

        values[outcome] = max(value, 1e-9)

    total = sum(values.values())

    if total <= 0:
        raise ValueError("Probability total must be positive.")

    return {
        outcome: value / total
        for outcome, value in values.items()
    }


def odds_to_probs(odds):
    if not odds or len(odds) != 3:
        return None

    if any(not math.isfinite(float(odd)) or float(odd) <= 1
           for odd in odds):
        return None

    raw = [1 / float(odd) for odd in odds]
    total = sum(raw)

    return {
        "home": raw[0] / total,
        "draw": raw[1] / total,
        "away": raw[2] / total,
    }


def apply_temperature(probabilities, temperature):
    if temperature <= 0:
        raise ValueError("Temperature must be positive.")

    probabilities = normalize_probabilities(probabilities)

    adjusted = {
        outcome: probabilities[outcome] ** (1 / temperature)
        for outcome in OUTCOMES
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

        first_loss = -math.log(
            max(record[first_key][actual], 1e-9)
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
    """
    Build predictions chronologically.

    All fixtures on the same date use only results from earlier dates.
    Results from the current date are added to history afterwards.
    """
    records = []
    history = []

    matches_by_date = defaultdict(list)

    for match in matches:
        matches_by_date[match["date"]].append(match)

    dates = sorted(matches_by_date)
    total_matches = len(matches)
    processed = 0
    skipped_form = 0
    missing_odds = 0

    print(f"Historical dates: {len(dates)}")
    print(f"Matches to process: {total_matches}")

    for match_date in dates:
        current_day_matches = matches_by_date[match_date]

        # Ratings are built only from matches before this date.
        ratings = build_elo_ratings(history)

        for match in current_day_matches:
            processed += 1

            try:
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
                    skipped_form += 1
                    continue

                prediction = predict_match(report)

                engine_probabilities = normalize_probabilities(
                    prediction["probabilities"]
                )

                bookmaker_probabilities = odds_to_probs(
                    match.get("odds")
                )

                if bookmaker_probabilities is None:
                    missing_odds += 1

                records.append({
                    "season": match["season"],
                    "date": match["date"],
                    "home_team": match["home_team"],
                    "away_team": match["away_team"],
                    "actual": match["result"],
                    "engine_probabilities": engine_probabilities,
                    "bookmaker_probabilities": bookmaker_probabilities,
                })

            except Exception as error:
                print(
                    "\nPREDICTION ERROR"
                    f"\nMatch: {match['home_team']} vs "
                    f"{match['away_team']}"
                    f"\nDate: {match_date}"
                    f"\nError: {error}"
                )
                raise

            if processed % 250 == 0:
                print(
                    f"Processed {processed}/{total_matches} "
                    f"| Predictions: {len(records)}"
                )

        # Add today's completed results only after predicting today's fixtures.
        history.extend(current_day_matches)

    print("\nPREDICTION BUILD SUMMARY")
    print("-" * 40)
    print(f"Matches processed: {processed}")
    print(f"Predictions created: {len(records)}")
    print(f"Skipped for insufficient form: {skipped_form}")
    print(f"Missing bookmaker odds: {missing_odds}")

    return records


def validate_season(records, test_season):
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

    print(f"\nSEASON {test_season}")
    print("=" * 55)
    print(f"Training predictions: {len(training_records)}")
    print(f"Test predictions: {len(test_records)}")
    print(f"Bookmaker comparisons: {len(comparison_records)}")

    if not training_records or not comparison_records:
        print("Insufficient data for this season.")
        return False

    # Temperature is selected using earlier seasons only.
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

    print(f"Selected temperature: {temperature:.2f}")
    print(f"Training log loss: {training_loss:.4f}")
    print(f"Original engine log loss: {raw_loss:.4f}")
    print(f"Calibrated engine log loss: {calibrated_loss:.4f}")
    print(f"Bookmaker log loss: {bookmaker_loss:.4f}")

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
            print("Result: evidence supports comparison system.")
        else:
            print("Result: inconclusive.")

    return True


def main():
    print("SPORTS MACHINE - ROLLING SEASON VALIDATION")
    print("=" * 55)

    matches = load_matches()

    print(f"Historical matches loaded: {len(matches)}")

    if not matches:
        raise RuntimeError(
            "No historical matches found. "
            "Check the data directory and CSV files."
        )

    available_seasons = sorted({
        match["season"] for match in matches
    })

    print(f"Available seasons: {available_seasons}")

    print("\nBuilding chronological predictions...")
    records = build_predictions(matches)

    if not records:
        raise RuntimeError(
            "Zero predictions created. "
            "Check match_engine, team form and historical data."
        )

    print(f"\nTotal predictions available: {len(records)}")

    validated_seasons = 0

    for test_season in SEASONS:
        if validate_season(records, test_season):
            validated_seasons += 1

    if validated_seasons == 0:
        raise RuntimeError(
            "No seasons could be validated. "
            "Check training and bookmaker comparison data."
        )

    print("\n" + "=" * 55)
    print("ROLLING VALIDATION COMPLETE")
    print(f"Seasons successfully validated: {validated_seasons}")
    print("=" * 55)


if __name__ == "__main__":
    main()
                
