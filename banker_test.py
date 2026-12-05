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

GROUPS = [
    ("All picks", lambda r: True),
    ("Engine 60%+", lambda r: r["top"] >= 0.60),
    ("Engine 70%+", lambda r: r["top"] >= 0.70),
    (
        "Engine 70%+ and market agrees",
        lambda r: r["top"] >= 0.70 and r["agree"],
    ),
    (
        "Engine 70%+, market agrees, market 70%+",
        lambda r: r["top"] >= 0.70 and r["agree"] and r["mkt"] >= 0.70,
    ),
    (
        "Engine 70%+, market agrees, market 75%+",
        lambda r: r["top"] >= 0.70 and r["agree"] and r["mkt"] >= 0.75,
    ),
    (
        "Engine 70%+, market agrees, market 80%+",
        lambda r: r["top"] >= 0.70 and r["agree"] and r["mkt"] >= 0.80,
    ),
    (
        "Engine 60%+, market agrees, market 75%+",
        lambda r: r["top"] >= 0.60 and r["agree"] and r["mkt"] >= 0.75,
    ),
    (
        "Market 80%+ and engine agrees",
        lambda r: r["agree"] and r["mkt"] >= 0.80,
    ),
]


def main():
    root = os.getcwd()
    rows = []
    dates = []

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
            book = odds_to_probs(match["odds"])
            favourite = max(book, key=book.get)

            rows.append({
                "top": prediction["probabilities"][pick],
                "mkt": book[pick],
                "agree": favourite == pick,
                "hit": pick == match["result"],
                "price": match["odds"][INDEX[pick]],
            })
            dates.append(match["date"])

    lines = ["# Sports Machine banker test", ""]

    if not rows:
        lines.append("No matches found.")
    else:
        span = (max(dates) - min(dates)).days
        weeks = max(1.0, span / 7)
        lines.append(f"Matches tested: {len(rows)} over {weeks:.0f} weeks")
        lines.append("")

        for label, rule in GROUPS:
            group = [r for r in rows if rule(r)]
            if not group:
                continue
            count = len(group)
            wins = sum(1 for r in group if r["hit"])
            average_price = sum(r["price"] for r in group) / count
            profit = sum(
                (r["price"] - 1) if r["hit"] else -1.0 for r in group
            )
            lines.append(label)
            lines.append(
                f"- {count} picks (about {count / weeks:.1f} a week)"
            )
            lines.append(
                f"- Won {wins / count:.1%}, lost {count - wins}"
            )
            lines.append(
                f"- Average price {average_price:.2f}, "
                f"return {profit / count:+.1%}"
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

# END OF FILE
