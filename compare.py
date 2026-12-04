import os

from tune import build_cases, default_params, evaluate
from backtest import load_matches

CANDIDATES = {
    "Old (current)": default_params(),
    "A (grid)": {
        "weights": {
            "form": 0.4,
            "venue": 0.25,
            "opponents": 0.2,
            "rest": 0.3,
            "strength": 1.5,
        },
        "home_advantage": 0.15,
        "draw_base": 0.35,
        "sharpness": 1.5,
    },
    "B (tune.py)": {
        "weights": {
            "form": 0.0,
            "venue": 0.062,
            "opponents": 1.897,
            "rest": 0.0,
            "strength": 1.312,
        },
        "home_advantage": 0.089,
        "draw_base": 0.316,
        "sharpness": 3.0,
    },
}

WINDOWS = [
    ("Last 372 matches", 372),
    ("Last 289 matches", 289),
    ("Last 180 matches (unseen by both)", 180),
]


def main():
    matches = load_matches()
    cases = build_cases(matches)

    lines = ["# Sports Machine compare", ""]

    for label, size in WINDOWS:
        subset = cases[-size:]
        lines.append(label)
        for name, params in CANDIDATES.items():
            loss, acc = evaluate(subset, params)
            lines.append(f"- {name}: log loss {loss:.3f}, accuracy {acc:.1%}")
        lines.append("")

    text = "\n".join(lines)
    print(text)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")


if __name__ == "__main__":
    main()
