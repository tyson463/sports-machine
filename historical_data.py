
import csv
import glob
from datetime import datetime


def parse_date(text):
    if not isinstance(text, str):
        return None

    for fmt in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(text.strip(), fmt)
        except ValueError:
            continue

    return None


def read_odds(row):
    for prefix in ("B365", "Avg"):
        try:
            home = float(row[prefix + "H"])
            draw = float(row[prefix + "D"])
            away = float(row[prefix + "A"])
        except (KeyError, TypeError, ValueError):
            continue

        if home > 1 and draw > 1 and away > 1:
            return (home, draw, away)

    return None


def load_matches(data_pattern="data/*.csv"):
    matches = []

    for path in sorted(glob.glob(data_pattern)):
        with open(path, newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                date = parse_date(row.get("Date") or "")
                home = (row.get("HomeTeam") or "").strip()
                away = (row.get("AwayTeam") or "").strip()

                try:
                    home_goals = int(row["FTHG"])
                    away_goals = int(row["FTAG"])
                except (KeyError, TypeError, ValueError):
                    continue

                if (
                    date is None
                    or not home
                    or not away
                    or home == away
                    or home_goals < 0
                    or away_goals < 0
                ):
                    continue

                if home_goals > away_goals:
                    result = "home"
                elif home_goals == away_goals:
                    result = "draw"
                else:
                    result = "away"

                season_start = date.year if date.month >= 7 else date.year - 1
                season = (
                    f"{season_start % 100:02d}"
                    f"{(season_start + 1) % 100:02d}"
                )

                matches.append({
                    "date": date,
                    "season": season,
                    "home_team": home,
                    "away_team": away,
                    "home_goals": home_goals,
                    "away_goals": away_goals,
                    "status": "completed",
                    "kickoff": date.strftime(
                        "%Y-%m-%dT15:00:00+00:00"
                    ),
                    "result": result,
                    "odds": read_odds(row),
                })

    matches.sort(key=lambda match: match["date"])
    return matches
    
