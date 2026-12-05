import math
import os

from elo import build_elo_ratings
from match_engine import analyze_match
from picks_data import MIN_GAMES, odds_to_probs
from picks_extra import load_extra_matches
from predictor import predict_match

NAMES = {
    "ARG": "Argentina",
    "AUT": "Austria",
    "BRA": "Brazil",
    "CHN": "China",
    "DNK": "Denmark",
    "FIN": "Finland",
    "IRL": "Ireland",
    "JPN": "Japan",
    "MEX": "Mexico",
    "NOR": "Norway",
    "POL": "Poland",
    "ROU": "Romania",
    "RUS": "Russia",
    "SWE": "Sweden",
    "SWZ": "Switzerland",
    "USA": "USA",
}


def show(lines):
    text = "\n".join(lines)
    print(text)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")


def main():
    code = os.environ.get("LEAGUE", "").strip()
    path = os.path.join("extra", f"{code}.csv")
    lines = [f"# Extra league test: {NAMES.get(code, code)} ({code})", ""]

    if not os.path.exists(path):
        lines.append("No data file.")
        show(lines)
        return

    matches = load_extra_matches(path)

    if not matches:
        lines.append("No matches loaded.")
        show(lines)
        return

    latest = max(m["date"] for m in matches)

    total = 0
    right = 0
    home_right = 0
    draws = 0
    loss = 0.0
    high_n = 0
    high_right = 0
    book_n = 0
    book_right = 0
    book_loss = 0.0
    engine_loss_on_book = 0.0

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
        actual = match["result"]
        chance = prediction["probabilities"][actual]
        engine_loss = -math.log(max(chance, 1e-9))
        hit = prediction["pick"] == actual

        total += 1
        loss += engine_loss
        if hit:
            right += 1
        if actual == "home":
            home_right += 1
        if actual == "draw":
            draws += 1

        if prediction["confidence"] == "high":
            high_n += 1
            if hit:
                high_right += 1

        if match["odds"]:
            probs = odds_to_probs(match["odds"])
            book_n += 1
            book_loss += -math.log(max(probs[actual], 1e-9))
            engine_loss_on_book += engine_loss
            if max(probs, key=probs.get) == actual:
                book_right += 1

    if not total:
        lines.append("No matches could be predicted.")
        show(lines)
        return

    accuracy = right / total
    home_rate = home_right / total

    lines.append(f"Latest match: {latest:%d/%m/%Y}")
    lines.append(f"Matches predicted: {total}")
    lines.append(f"Engine accuracy: {accuracy:.1%}")
    lines.append(f"Always-pick-home: {home_rate:.1%}")
    lines.append(f"Draw rate: {draws / total:.1%}")
    lines.append(f"Engine log loss: {loss / total:.3f}")

    gap = None
    if book_n:
        gap = (engine_loss_on_book - book_loss) / book_n
        lines.append(f"Matches with odds: {book_n}")
        lines.append(f"Bookmaker accuracy: {book_right / book_n:.1%}")
        lines.append(f"Bookmaker log loss: {book_loss / book_n:.3f}")
        lines.append(f"Gap to bookmaker: {gap:.3f}")

    if high_n:
        lines.append(
            f"High confidence: {high_right / high_n:.1%} ({high_n} matches)"
        )

    beats_home = accuracy - home_rate >= 0.04
    close_enough = gap is None or gap <= 0.06
    verdict = "PASS" if beats_home and close_enough else "WEAK"
    lines.append("")
    lines.append(f"Verdict: {verdict}")

    show(lines)


if __name__ == "__main__":
    main()

# END OF FILE
