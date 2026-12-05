import os
from datetime import timedelta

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
LENGTHS = [2, 3]


def run_length(best, first, last, length):
    slips = 0
    wins = 0
    profit = 0.0
    best_win = 0.0
    total_odds = 0.0
    streak = 0
    worst = 0

    day = first
    while day + timedelta(days=length - 1) <= last:
        legs = [best.get(day + timedelta(days=i)) for i in range(length)]
        if all(legs):
            slips += 1
            product = 1.0
            for leg in legs:
                product *= leg["price"]
            total_odds += product
            if all(leg["hit"] for leg in legs):
                wins += 1
                gain = product - 1
                profit += gain
                best_win = max(best_win, gain)
                streak = 0
            else:
                profit -= 1
                streak += 1
                worst = max(worst, streak)
        day += timedelta(days=length)

    return slips, wins, profit, best_win, worst, total_odds


def main():
    root = os.getcwd()
    best = {}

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
            top = prediction["probabilities"][pick]
            day = match["date"].date()

            current = best.get(day)
            if current is None or top > current["top"]:
                best[day] = {
                    "top": top,
                    "price": match["odds"][INDEX[pick]],
                    "hit": pick == match["result"],
                }

    lines = ["# Sports Machine cross-day slips test", ""]
    lines.append("One slip per block of days.")
    lines.append("Each leg is the engine's strongest pick of that day.")
    lines.append("1 unit staked per slip at the bookmaker prices.")
    lines.append("")

    if not best:
        lines.append("No picks found.")
    else:
        first = min(best)
        last = max(best)
        lines.append(f"Days with a pick: {len(best)}")
        lines.append("")

        for length in LENGTHS:
            slips, wins, profit, big, worst, odds = run_length(
                best, first, last, length
            )
            lines.append(f"{length}-day slips")
            if not slips:
                lines.append("- Not enough days in a row")
                lines.append("")
                continue
            lines.append(f"- Slips made: {slips}")
            lines.append(f"- Slips that won: {wins} ({wins / slips:.1%})")
            lines.append(f"- Average combined odds: {odds / slips:.2f}")
            lines.append(f"- Net result: {profit:+.1f} units")
            lines.append(f"- Return per slip: {profit / slips:+.1%}")
            lines.append(f"- Biggest single win: {big:+.1f} units")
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
