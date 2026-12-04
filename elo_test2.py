import os

import tune
from backtest import load_matches
from elo import _clean_name

OFFSETS = [0, -50, -100, -150]
WARMUP = 200  # the first matches, when every team is new


def ratings_with_newcomers(
    matches, offset, k=20, home_advantage=65, start_rating=1500
):
    ratings = {}
    seen = 0

    for match in matches:
        if match.get("status") != "completed":
            continue

        home = _clean_name(match.get("home_team"))
        away = _clean_name(match.get("away_team"))

        if home is None or away is None or home == away:
            continue

        home_goals = match.get("home_goals")
        away_goals = match.get("away_goals")

        if not isinstance(home_goals, (int, float)) or not isinstance(
            away_goals, (int, float)
        ):
            continue

        for team in (home, away):
            if team not in ratings:
                extra = offset if seen >= WARMUP else 0
                ratings[team] = start_rating + extra

        home_rating = ratings[home]
        away_rating = ratings[away]

        gap = (home_rating + home_advantage) - away_rating
        expected_home = 1 / (1 + 10 ** (-gap / 400))

        if home_goals > away_goals:
            actual_home = 1.0
        elif home_goals == away_goals:
            actual_home = 0.5
        else:
            actual_home = 0.0

        goal_gap = abs(home_goals - away_goals)

        if goal_gap <= 1:
            multiplier = 1.0
        elif goal_gap == 2:
            multiplier = 1.5
        else:
            multiplier = (11 + goal_gap) / 8

        change = k * multiplier * (actual_home - expected_home)

        ratings[home] = home_rating + change
        ratings[away] = away_rating - change
        seen += 1

    return {team: round(value, 2) for team, value in ratings.items()}


def main():
    matches = load_matches()
    params = tune.default_params()

    lines = ["# Sports Machine newcomer test", ""]
    lines.append("Starting rating for newly promoted teams.")
    lines.append("Offset 0 is what the engine uses now.")
    lines.append("")

    for offset in OFFSETS:
        tune.build_elo_ratings = (
            lambda history, offset=offset: ratings_with_newcomers(
                history, offset
            )
        )
        cases = tune.build_cases(matches)
        half = len(cases) // 2

        first = tune.evaluate(cases[:half], params)
        second = tune.evaluate(cases[half:], params)
        overall = tune.evaluate(cases, params)

        lines.append(f"Offset {offset}")
        lines.append(f"- First half: log loss {first[0]:.3f}")
        lines.append(f"- Second half: log loss {second[0]:.3f}")
        lines.append(
            f"- Overall: log loss {overall[0]:.3f}, "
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
