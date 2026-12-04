import itertools
import math
import os

from backtest import MIN_GAMES, load_matches, odds_to_probs
from elo import build_elo_ratings
from match_engine import analyze_match
from predictor import (
    DRAW_BASE,
    HOME_ADVANTAGE,
    SHARPNESS,
    WEIGHTS,
    predict_match,
)


def build_cases(matches):
    cases = []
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

        cases.append({
            "report": report,
            "actual": match["result"],
            "odds": match["odds"],
        })
    return cases


def make_settings(sharp, draw, home, strength, form, venue):
    return {
        "sharpness": sharp,
        "draw_base": draw,
        "home_advantage": home,
        "weights": {"strength": strength, "form": form, "venue": venue},
    }


def describe(s):
    w = s["weights"]
    return (
        f"sharp {s['sharpness']}, draw {s['draw_base']}, "
        f"home {s['home_advantage']}, strength {w['strength']}, "
        f"form {w['form']}, venue {w['venue']}"
    )


def score(cases, settings):
    loss = 0.0
    right = 0
    for case in cases:
        prediction = predict_match(
            case["report"],
            weights=settings["weights"],
            home_advantage=settings["home_advantage"],
            draw_base=settings["draw_base"],
            sharpness=settings["sharpness"],
        )
        chance = prediction["probabilities"][case["actual"]]
        loss += -math.log(max(chance, 1e-9))
        if prediction["pick"] == case["actual"]:
            right += 1
    return loss / len(cases), right / len(cases)


def bookmaker_loss(cases):
    loss = 0.0
    count = 0
    for case in cases:
        if case["odds"]:
            probs = odds_to_probs(case["odds"])
            loss += -math.log(max(probs[case["actual"]], 1e-9))
            count += 1
    if not count:
        return None
    return loss / count


def main():
    matches = load_matches()
    cases = build_cases(matches)

    if len(cases) < 50:
        print("Not enough matches to tune.")
        return

    cut = int(len(cases) * 0.6)
    tune_cases = cases[:cut]
    test_cases = cases[cut:]

    default = make_settings(
        SHARPNESS,
        DRAW_BASE,
        HOME_ADVANTAGE,
        WEIGHTS["strength"],
        WEIGHTS["form"],
        WEIGHTS["venue"],
    )

    grid = itertools.product(
        [1.0, 1.5, 2.0, 2.5],
        [0.25, 0.30, 0.35],
        [0.15, 0.25, 0.35],
        [1.0, 1.5, 2.0],
        [0.4, 0.8, 1.2],
        [0.25, 0.5, 0.75],
    )

    results = []
    for combo in grid:
        settings = make_settings(*combo)
        loss, _ = score(tune_cases, settings)
        results.append((loss, settings))

    results.sort(key=lambda item: item[0])

    default_tune, _ = score(tune_cases, default)
    default_test, default_acc = score(test_cases, default)
    book_test = bookmaker_loss(test_cases)

    lines = ["# Sports Machine tuning", ""]
    lines.append(f"Combinations tried: {len(results)}")
    lines.append(f"Tuned on {len(tune_cases)} older matches")
    lines.append(f"Checked on {len(test_cases)} newer matches")
    lines.append("")
    lines.append("Current settings:")
    lines.append(f"- {describe(default)}")
    lines.append(f"- Tune log loss: {default_tune:.3f}")
    lines.append(f"- Test log loss: {default_test:.3f}")
    lines.append(f"- Test accuracy: {default_acc:.1%}")
    lines.append("")
    lines.append("Top 5 settings found:")

    for loss, settings in results[:5]:
        test_loss, test_acc = score(test_cases, settings)
        lines.append(f"- {describe(settings)}")
        lines.append(
            f"  tune {loss:.3f}, test {test_loss:.3f}, "
            f"test accuracy {test_acc:.1%}"
        )

    if book_test is not None:
        lines.append("")
        lines.append(f"Bookmaker test log loss: {book_test:.3f}")

    report_text = "\n".join(lines)
    print(report_text)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(report_text + "\n")


if __name__ == "__main__":
    main()
