import os
from collections import defaultdict

from elo import build_elo_ratings
from match_engine import analyze_match
from picks_data import MIN_GAMES, load_matches
from predictor import predict_match

LEAGUES = [
    "E0", "D1", "SP1", "I1", "F1",
    "N1", "P1", "T1", "G1", "SC0",
    "EC", "E2",
]
INDEX = {"home": 0, "draw": 1, "away": 2}
SIZES = [3, 5, 10]


def run_size(days, size):
    slips = 0
    wins = 0
    profit = 0.0
    best = 0.0
    streak = 0
    worst_streak = 0

    for day in sorted(days):
        picks = sorted(days[day], key=lambda p: p["top"], reverse=True)
        if len(picks) < size:
            continue

        chosen = picks[:size]
        slips += 1

        if all(p["hit"] for p in chosen):
            product = 1.0
            for p in chosen:
                product *= p["price"]
            wins += 1
            gain = product - 1
            profit += gain
            best = max(best, gain)
            streak = 0
        else:
            profit -= 1
            streak += 1
            worst_streak = max(worst_streak, streak)

    return slips, wins, profit, best, worst_streak


def main():
    root = os.getcwd()
    days = defaultdict(list)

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

            days[match["date"].date()].append({
                "top": prediction["probabilities"][pick],
                "price": match["odds"][INDEX[pick]],
                "hit": pick == match["result"],
            })

    lines = ["# Sports Machine slips test", ""]
    lines.append("Each day: the engine's strongest picks, one slip.")
    lines.append("1 unit staked per slip at the bookmaker prices.")
    lines.append(f"Days with at least one pick: {len(days)}")
    lines.append("")

    for size in SIZES:
        slips, wins, profit, best, worst = run_size(days, size)
        lines.append(f"{size}-match slips")
        if not slips:
            lines.append("- Not enough matches on any day")
            lines.append("")
            continue
        lines.append(f"- Slips made: {slips}")
        lines.append(f"- Slips that won: {wins} ({wins / slips:.1%})")
        lines.append(f"- Net result: {profit:+.1f} units")
        lines.append(f"- Return per slip: {profit / slips:+.1%}")
        lines.append(f"- Biggest single win: {best:+.1f} units")
        lines.append(f"- Longest losing run: {worst} slips")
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
