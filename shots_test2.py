import math
import os

import predictor
import tune
from backtest import load_matches
from shots_test import (
    base_diff,
    build_team_games,
    load_shots,
    shot_feature,
)

WINDOW = 10
WEIGHT_OPTIONS = [0.0, 0.25, 0.5, 0.75, 1.0]
SHARPNESS_OPTIONS = [1.5, 2.0, 2.5, 3.0]


def probabilities(diff, sharpness):
    draw = predictor.DRAW_BASE * math.exp(-abs(diff))
    remaining = 1 - draw
    home_raw = 1 / (1 + math.exp(-sharpness * diff))
    return {
        "home": round(remaining * home_raw, 3),
        "draw": round(draw, 3),
        "away": round(remaining * (1 - home_raw), 3),
    }


def evaluate(items, weight, sharpness):
    loss = 0.0
    right = 0
    for base, feature, actual in items:
        probs = probabilities(base + weight * feature, sharpness)
        loss += -math.log(max(probs[actual], 1e-9))
        if max(probs, key=probs.get) == actual:
            right += 1
    return loss / len(items), right / len(items)


def main():
    matches = load_matches()
    shots = load_shots()
    games = build_team_games(matches, shots)
    cases = tune.build_cases(matches)

    items = [
        (
            base_diff(report),
            shot_feature(matches[index], games, WINDOW),
            actual,
        )
        for index, report, actual in cases
    ]
    half = len(items) // 2

    lines = ["# Sports Machine shots test 2", ""]
    lines.append(f"Shots from the last {WINDOW} games.")
    lines.append("Weight 0.0 with sharpness 3.0 is what the engine uses now.")
    lines.append("")

    for sharpness in SHARPNESS_OPTIONS:
        lines.append(f"Sharpness {sharpness}")
        for weight in WEIGHT_OPTIONS:
            first = evaluate(items[:half], weight, sharpness)
            second = evaluate(items[half:], weight, sharpness)
            overall = evaluate(items, weight, sharpness)
            lines.append(
                f"- Weight {weight}: first {first[0]:.3f}, "
                f"second {second[0]:.3f}, overall {overall[0]:.3f}, "
                f"accuracy {overall[1]:.1%}"
            )
        lines.append("")

    text = "\n".join(lines)
    print(text)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")


if __name__ == "__main__":
    main()
