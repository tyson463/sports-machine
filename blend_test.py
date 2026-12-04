import math
import os

import tune
from backtest import load_matches, odds_to_probs

BLEND_OPTIONS = [0.0, 0.25, 0.5, 0.75, 1.0]


def blend(engine, book, weight):
    return {k: (1 - weight) * engine[k] + weight * book[k] for k in engine}


def evaluate(items, weight):
    loss = 0.0
    right = 0
    for engine, book, actual in items:
        probs = blend(engine, book, weight)
        loss += -math.log(max(probs[actual], 1e-9))
        if max(probs, key=probs.get) == actual:
            right += 1
    return loss / len(items), right / len(items)


def main():
    matches = load_matches()
    cases = tune.build_cases(matches)
    params = tune.default_params()

    items = []
    for index, report, actual in cases:
        odds = matches[index]["odds"]
        if not odds:
            continue
        engine = tune.predict_match(report, **params)["probabilities"]
        items.append((engine, odds_to_probs(odds), actual))

    half = len(items) // 2

    lines = ["# Sports Machine blend test", ""]
    lines.append(f"Matches with odds: {len(items)}")
    lines.append("Bookmaker weight 0.0 = engine only, 1.0 = bookmaker only.")
    lines.append("")

    for weight in BLEND_OPTIONS:
        first = evaluate(items[:half], weight)
        second = evaluate(items[half:], weight)
        overall = evaluate(items, weight)
        lines.append(
            f"- Bookmaker weight {weight}: first {first[0]:.3f}, "
            f"second {second[0]:.3f}, overall {overall[0]:.3f}, "
            f"accuracy {overall[1]:.1%}"
        )

    text = "\n".join(lines)
    print(text)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")


if __name__ == "__main__":
    main()
