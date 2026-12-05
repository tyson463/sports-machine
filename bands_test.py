import os

from elo import build_elo_ratings
from match_engine import analyze_match
from picks_data import MIN_GAMES, load_matches
from predictor import predict_match

LEAGUES = ["E0", "D1", "SP1", "I1", "F1"]

BANDS = [
    (0.00, 0.45),
    (0.45, 0.50),
    (0.50, 0.55),
    (0.55, 0.60),
    (0.60, 0.70),
    (0.70, 0.80),
    (0.80, 1.01),
]


def main():
    root = os.getcwd()
    rows = []

    for code in LEAGUES:
        folder = os.path.join(root, "leagues", code)
        if not os.path.isdir(folder):
            continue

        os.chdir(folder)
        matches = load_matches()
        os.chdir(root)

        for match in matches:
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

            prediction = predict_match(report)
            top = prediction["probabilities"][prediction["pick"]]
            hit = 1 if prediction["pick"] == match["result"] else 0
            rows.append((top, hit))

    lines = ["# Sports Machine bands test", ""]
    lines.append(f"Predictions checked: {len(rows)}")
    lines.append("")
    lines.append("Band: matches, engine said, actually won")

    for low, high in BANDS:
        group = [r for r in rows if low <= r[0] < high]
        if not group:
            continue
        said = sum(r[0] for r in group) / len(group)
        won = sum(r[1] for r in group) / len(group)
        label = f"{low:.0%} to {min(high, 1.0):.0%}"
        lines.append(
            f"- {label}: {len(group)} matches, "
            f"said {said:.0%}, won {won:.0%}"
        )

    text = "\n".join(lines)
    print(text)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")


if __name__ == "__main__":
    main()

# END OF FILE
