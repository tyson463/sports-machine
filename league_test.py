        
import math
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


def load_league_matches(root, code):
    folder = os.path.join(root, "leagues", code)

    if not os.path.isdir(folder):
        return None

    previous_directory = os.getcwd()

    try:
        os.chdir(folder)
        return load_matches()
    finally:
        os.chdir(previous_directory)


def main():
    root = os.getcwd()
    params = tune.default_params()

    lines = ["# Sports Machine league test", ""]
    all_total = 0
    all_right = 0

    for code, name in LEAGUES.items():
        matches = load_league_matches(root, code)

        if matches is None:
            lines.append(f"{name}: no data folder")
            lines.append("")
            continue

        if not matches:
            lines.append(f"{name}: no matches loaded")
            lines.append("")
            continue

        cases = tune.build_cases(matches)

        if not cases:
            lines.append(f"{name}: no eligible prediction cases")
            lines.append("")
            continue

        loss, accuracy = tune.evaluate(cases, params)

        home_right = 0
        engine_right = 0

        high_n = 0
        high_right = 0

        book_n = 0
        book_loss = 0.0
        book_right = 0

        for index, report, actual in cases:
            prediction = predict_match(report, **params)

            if actual == "home":
                home_right += 1

            if prediction["pick"] == actual:
                engine_right += 1

            if prediction["confidence"] == "high":
                high_n += 1

                if prediction["pick"] == actual:
                    high_right += 1

            odds = matches[index]["odds"]

            if odds:
                probs = odds_to_probs(odds)

                book_n += 1
                book_loss += -math.log(
                    max(probs[actual], 1e-9)
                )

                if max(probs, key=probs.get) == actual:
                    book_right += 1

        all_total += len(cases)
        all_right += engine_right

        lines.append(name)
        lines.append(f"- Matches predicted: {len(cases)}")
        lines.append(f"- Engine accuracy: {accuracy:.1%}")
        lines.append(
            f"- Always-pick-home: {home_right / len(cases):.1%}"
        )
        lines.append(f"- Engine log loss: {loss:.3f}")

        if book_n:
            lines.append(
                f"- Bookmaker accuracy: {book_right / book_n:.1%}"
            )
            lines.append(
                f"- Bookmaker log loss: {book_loss / book_n:.3f}"
            )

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

    report_text = "\n".join(lines)
    print(report_text)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")

    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(report_text + "\n")


if __name__ == "__main__":
    main()
    
