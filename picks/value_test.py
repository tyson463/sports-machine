import os

from elo import build_elo_ratings
from match_engine import analyze_match
from picks_data import MIN_GAMES, load_matches, odds_to_probs
from predictor import predict_match

LEAGUES = [
    "E0", "D1", "SP1", "I1", "F1",
    "N1", "P1", "T1", "G1", "SC0",
    "EC", "E2",
]
INDEX = {"home": 0, "draw": 1, "away": 2}

EDGE_BANDS = [
    (-1.0, 0.0),
    (0.0, 0.05),
    (0.05, 0.10),
    (0.10, 1.0),
]


def summary(group):
    count = len(group)
    wins = sum(1 for r in group if r["hit"])
    profit = sum(r["profit"] for r in group)
    return (
        f"{count} bets, won {wins / count:.1%}, "
        f"return {profit / count:+.1%}"
    )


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
            if not match["odds"]:
                continue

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
            pick = prediction["pick"]
            engine_p = prediction["probabilities"][pick]
            market_p = odds_to_probs(match["odds"])[pick]
            price = match["odds"][INDEX[pick]]
            hit = pick == match["result"]

            rows.append({
                "confidence": prediction["confidence"],
                "edge": engine_p - market_p,
                "hit": hit,
                "profit": (price - 1) if hit else -1.0,
            })

    lines = ["# Sports Machine value test", ""]
    lines.append("1 unit on the pick at the bookmaker price.")
    lines.append("Return of +0.0% means break even.")
    lines.append("")

    if not rows:
        lines.append("No bets found.")
    else:
        lines.append(f"All picks: {summary(rows)}")

        high = [r for r in rows if r["confidence"] == "high"]
        if high:
            lines.append(f"High confidence only: {summary(high)}")

        lines.append("")
        lines.append("By edge (engine chance minus market chance):")
        for low, top in EDGE_BANDS:
            group = [r for r in rows if low <= r["edge"] < top]
            if group:
                label = f"{low:+.0%} to {min(top, 1.0):+.0%}"
                lines.append(f"- {label}: {summary(group)}")

        both = [
            r for r in rows
            if r["confidence"] == "high" and r["edge"] >= 0.05
        ]
        if both:
            lines.append("")
            lines.append(
                f"High confidence and edge 5%+: {summary(both)}"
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
