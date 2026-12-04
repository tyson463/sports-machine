import json
import math
import os
import random

from backtest import MIN_GAMES, load_matches
from elo import build_elo_ratings
from match_engine import analyze_match
from predictor import (
    DRAW_BASE,
    HOME_ADVANTAGE,
    SHARPNESS,
    WEIGHTS,
    predict_match,
)

TRIALS = int(os.environ.get("TUNE_TRIALS", "2000"))
POLISH_STEPS = int(os.environ.get("TUNE_POLISH", "2000"))

TUNED_WEIGHTS = ["form", "venue", "opponents", "rest", "strength"]

BOUNDS = {
    "form": (0.0, 2.0),
    "venue": (0.0, 2.0),
    "opponents": (0.0, 2.0),
    "rest": (0.0, 1.5),
    "strength": (0.0, 3.0),
    "home_advantage": (0.0, 0.5),
    "draw_base": (0.20, 0.35),
    "sharpness": (0.5, 3.0),
}


def build_cases(matches):
    """Build each match's report once, using only earlier games."""
    cases = []

    for index, match in enumerate(matches):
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

        cases.append((index, report, match["result"]))

    return cases


def evaluate(cases, params):
    """Return (log loss, accuracy) for these settings."""
    loss = 0.0
    right = 0

    for _, report, actual in cases:
        prediction = predict_match(report, **params)
        loss += -math.log(max(prediction["probabilities"][actual], 1e-9))
        if prediction["pick"] == actual:
            right += 1

    return loss / len(cases), right / len(cases)


def default_params():
    return {
        "weights": {name: WEIGHTS[name] for name in TUNED_WEIGHTS},
        "home_advantage": HOME_ADVANTAGE,
        "draw_base": DRAW_BASE,
        "sharpness": SHARPNESS,
    }


def clip(name, value):
    low, high = BOUNDS[name]
    return max(low, min(high, value))


def random_params(rng):
    return {
        "weights": {
            name: rng.uniform(*BOUNDS[name]) for name in TUNED_WEIGHTS
        },
        "home_advantage": rng.uniform(*BOUNDS["home_advantage"]),
        "draw_base": rng.uniform(*BOUNDS["draw_base"]),
        "sharpness": rng.uniform(*BOUNDS["sharpness"]),
    }


def nudge(params, rng):
    """A small random change to one setting."""
    new = {
        "weights": dict(params["weights"]),
        "home_advantage": params["home_advantage"],
        "draw_base": params["draw_base"],
        "sharpness": params["sharpness"],
    }

    choice = rng.choice(TUNED_WEIGHTS + ["home_advantage", "draw_base", "sharpness"])
    low, high = BOUNDS[choice]
    step = rng.gauss(0, (high - low) * 0.08)

    if choice in TUNED_WEIGHTS:
        new["weights"][choice] = clip(choice, new["weights"][choice] + step)
    else:
        new[choice] = clip(choice, new[choice] + step)

    return new


def rounded(params):
    return {
        "weights": {k: round(v, 3) for k, v in params["weights"].items()},
        "home_advantage": round(params["home_advantage"], 3),
        "draw_base": round(params["draw_base"], 3),
        "sharpness": round(params["sharpness"], 3),
    }


def main():
    matches = load_matches()

    if len(matches) < 200:
        print("Not enough match data in the data folder.")
        return

    split = len(matches) // 2
    print(f"Building reports for {len(matches)} matches...")
    cases = build_cases(matches)

    train = [case for case in cases if case[0] < split]
    test = [case for case in cases if case[0] >= split]

    rng = random.Random(42)

    start = default_params()
    best = start
    best_loss, _ = evaluate(train, start)

    for _ in range(TRIALS):
        candidate = random_params(rng)
        loss, _ = evaluate(train, candidate)
        if loss < best_loss:
            best, best_loss = candidate, loss

    for _ in range(POLISH_STEPS):
        candidate = nudge(best, rng)
        loss, _ = evaluate(train, candidate)
        if loss < best_loss:
            best, best_loss = candidate, loss

    start_train = evaluate(train, start)
    start_test = evaluate(test, start)
    best_train = evaluate(train, best)
    best_test = evaluate(test, best)

    improved = best_test[0] < start_test[0]

    lines = [
        "# Sports Machine tuning",
        "",
        f"Tuned on first {len(train)} matches, checked on the next {len(test)} (unseen).",
        "",
        "| | Log loss | Accuracy |",
        "|---|---|---|",
        f"| Old settings, tuned part | {start_train[0]:.3f} | {start_train[1]:.1%} |",
        f"| New settings, tuned part | {best_train[0]:.3f} | {best_train[1]:.1%} |",
        f"| Old settings, UNSEEN part | {start_test[0]:.3f} | {start_test[1]:.1%} |",
        f"| New settings, UNSEEN part | {best_test[0]:.3f} | {best_test[1]:.1%} |",
        "",
        "Better on unseen matches: " + ("YES" if improved else "NO"),
        "",
        "Best settings found:",
        json.dumps(rounded(best), indent=2),
    ]

    text = "\n".join(lines)
    print(text)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")


if __name__ == "__main__":
    main()
  
