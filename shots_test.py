import csv
import glob
import math
import os

import predictor
import tune
from backtest import load_matches, parse_date

WINDOWS = [5, 10]
WEIGHT_OPTIONS = [0.0, 0.25, 0.5, 0.75, 1.0]
MIN_SHOT_GAMES = 3


def load_shots():
    shots = {}
    for path in sorted(glob.glob("data/*.csv")):
        with open(path, newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                date = parse_date(row.get("Date") or "")
                home = (row.get("HomeTeam") or "").strip()
                away = (row.get("AwayTeam") or "").strip()
                try:
                    hst = float(row["HST"])
                    ast = float(row["AST"])
                except (KeyError, TypeError, ValueError):
                    continue
                if date is None or not home or not away:
                    continue
                shots[(date, home, away)] = (hst, ast)
    return shots


def build_team_games(matches, shots):
    games = {}
    for match in matches:
        key = (match["date"], match["home_team"], match["away_team"])
        data = shots.get(key)
        if data is None:
            continue
        hst, ast = data
        games.setdefault(match["home_team"], []).append(
            (match["date"], hst, ast)
        )
        games.setdefault(match["away_team"], []).append(
            (match["date"], ast, hst)
        )
    return games


def net_shots(games, team, date, window):
    earlier = [g for g in games.get(team, []) if g[0] < date]
    recent = earlier[-window:]
    if len(recent) < MIN_SHOT_GAMES:
        return None
    return sum(g[1] - g[2] for g in recent) / len(recent)


def shot_feature(match, games, window):
    home = net_shots(games, match["home_team"], match["date"], window)
    away = net_shots(games, match["away_team"], match["date"], window)
    if home is None or away is None:
        return 0.0
    return max(-1.5, min(1.5, (home - away) / 4))


def base_diff(report):
    components = {
        "form": predictor._difference(
            predictor._form_rating(report.get("home_form")),
            predictor._form_rating(report.get("away_form")),
        ),
        "venue": predictor._difference(
            predictor._venue_rating(report.get("home_venue"), "home"),
            predictor._venue_rating(report.get("away_venue"), "away"),
        ),
        "opponents": predictor._opponent_difference(
            report.get("home_opponents"),
            report.get("away_opponents"),
        ),
        "rest": predictor._rest_difference(
            report.get("home_congestion"),
            report.get("away_congestion"),
        ),
        "squad": predictor._squad_difference(
            report.get("squad_comparison")
        ),
        "strength": predictor._strength_difference(report.get("ratings")),
    }
    total = predictor.HOME_ADVANTAGE
    for name, value in components.items():
        if value is not None:
            total += predictor.WEIGHTS[name] * value
    return total


def probabilities(diff):
    draw = predictor.DRAW_BASE * math.exp(-abs(diff))
    remaining = 1 - draw
    home_raw = 1 / (1 + math.exp(-predictor.SHARPNESS * diff))
    return {
        "home": round(remaining * home_raw, 3),
        "draw": round(draw, 3),
        "away": round(remaining * (1 - home_raw), 3),
    }


def evaluate(items, weight):
    loss = 0.0
    right = 0
    for base, feature, actual in items:
        probs = probabilities(base + weight * feature)
        loss += -math.log(max(probs[actual], 1e-9))
        if max(probs, key=probs.get) == actual:
            right += 1
    return loss / len(items), right / len(items)


def main():
    matches = load_matches()
    shots = load_shots()
    games = build_team_games(matches, shots)
    cases = tune.build_cases(matches)

    lines = ["# Sports Machine shots test", ""]
    lines.append(f"Matches with shot data: {len(shots)}")
    lines.append("Weight 0.0 is what the engine uses now.")
    lines.append("")

    for window in WINDOWS:
        items = [
            (
                base_diff(report),
                shot_feature(matches[index], games, window),
                actual,
            )
            for index, report, actual in cases
        ]
        half = len(items) // 2

        lines.append(f"Shots from the last {window} games")
        for weight in WEIGHT_OPTIONS:
            first = evaluate(items[:half], weight)
            second = evaluate(items[half:], weight)
            overall = evaluate(items, weight)
            lines.append(
                f"- Weight {weight}: first {first[0]:.3f}, "
                f"second {second[0]:.3f}, overall {overall[0]:.3f}, "
                f"accuracy {overall[1]:.1%}"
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
