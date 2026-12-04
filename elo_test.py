import os

import tune
from backtest import load_matches
from elo import build_elo_ratings

K_VALUES = [10, 20, 30, 45]


def main():
    matches = load_matches()
    params = tune.default_params()

    lines = ["# Sports Machine Elo test", ""]
    lines.append("Current predictor settings, different Elo speeds (k).")
    lines.append("k = 20 is what the engine uses now.")
    lines.append("")

    for k in K_VALUES:
        tune.build_elo_ratings = (
            lambda history, k=k: build_elo_ratings(history, k=k)
        )
        cases = tune.build_cases(matches)
        half = len(cases) // 2

        first = tune.evaluate(cases[:half], params)
        second = tune.evaluate(cases[half:], params)
        overall = tune.evaluate(cases, params)

        lines.append(f"k = {k}")
        lines.append(f"- First half: log loss {first[0]:.3f}")
        lines.append(f"- Second half: log loss {second[0]:.3f}")
        lines.append(
            f"- Overall: log loss {overall[0]:.3f}, "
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
