import os

import tune
from backtest import load_matches, odds_to_probs
from predictor import predict_match

LEAGUES = {
    "E0": "Premier League",
    "D1": "Bundesliga",
    "SP1": "La Liga",
    "I1": "Serie A",
    "F1": "Ligue 1",
}


def main():
    root = os.getcwd()
    params = tune.default_params()

    lines = ["# Sports Machine league test", ""]
    all_total = 0
    all_right = 0

    for code, name in LEAGUES.items():
        folder = os.path.join(root, "leagues", code)
        if not os.path.isdir(folder):
            lines.append(f"{name}: no data folder")
            lines.append("")
            continue

        os.chdir(folder)
        matches = load_matches()
        os.chdir(root)

        if not matches:
            lines.append(f"{name}: no matches loaded")
            lines.append("")
            continue

        cases = tune.build_cases(matches)
        loss, accuracy = tune.evaluate(cases, params)

        home_right = 0
        high_n = 0
        high_right = 0
        book_n = 0
        book_loss = 0.0
        book_right = 0

        for index, report, actual in cases:
            prediction = predict_match(report, **params)

            if actual == "home":
                home_right += 1

            if prediction["confidence"] == "high":
                high_n += 1
                if prediction["pick"] == actual:
                    high_right += 1

            odds = matches[index]["odds"]
            if odds:
                probs = odds_to_probs(odds)
                book_n += 1
                book_loss += -tune.math.log(max(probs[actual], 1e-9))
                if max(probs, key=probs.get) == actual:
                    book_right += 1

        all_total += len(cases)
        all_right += round(accuracy * len(cases))

        lines.append(f"{name}")
        lines.append(f"- Matches predicted: {len(cases)}")
        lines.append(f"- Engine accuracy: {accuracy:.1%}")
        lines.append(f"- Always-pick-home: {home_right / len(cases):.1%}")
        lines.append(f"- Engine log loss: {loss:.3f}")
        if book_n:
            lines.append(f"- Bookmaker accuracy: {book_right / book_n:.1%}")
            lines.append(f"- Bookmaker log loss: {book_loss / book_n:.3f}")
        if high_n:
            lines.append(
                f"- High confidence: {high_right / high_n:.1%} "
                f"({high_n} matches)"
            )
        lines.append("")

    if all_total:
        lines.append(
            f"All leagues: {all_total} matches, "
            f"accuracy {all_right / all_total:.1%}"
        )

    text = "\n".join(lines)
    print(text)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")


if __name__ == "__main__":
    main()
