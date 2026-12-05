import csv
import io
from datetime import datetime

from picks_data import parse_date, read_text

CUTOFF = datetime(2021, 7, 1)

ODDS_PREFIXES = [
    "AvgC", "B365C", "PSC", "MaxC",
    "Avg", "B365", "P", "Max",
]


def pick_odds(row):
    for prefix in ODDS_PREFIXES:
        try:
            h = float(row[prefix + "H"])
            d = float(row[prefix + "D"])
            a = float(row[prefix + "A"])
        except (KeyError, TypeError, ValueError):
            continue
        if h > 1 and d > 1 and a > 1:
            return (h, d, a)
    return None


def load_extra_matches(path):
    matches = []
    text = read_text(path)

    for row in csv.DictReader(io.StringIO(text, newline="")):
        date = parse_date(row.get("Date") or "")
        home = (row.get("Home") or "").strip()
        away = (row.get("Away") or "").strip()

        if date is None or date < CUTOFF or not home or not away:
            continue

        try:
            home_goals = int(row["HG"])
            away_goals = int(row["AG"])
        except (KeyError, TypeError, ValueError):
            continue

        if home_goals > away_goals:
            result = "home"
        elif home_goals == away_goals:
            result = "draw"
        else:
            result = "away"

        clock = (row.get("Time") or "").strip()
        if len(clock) != 5 or clock[2] != ":":
            clock = "15:00"

        matches.append({
            "date": date,
            "home_team": home,
            "away_team": away,
            "home_goals": home_goals,
            "away_goals": away_goals,
            "status": "completed",
            "kickoff": f"{date:%Y-%m-%d}T{clock}:00+00:00",
            "result": result,
            "odds": pick_odds(row),
        })

    matches.sort(key=lambda m: m["date"])
    return matches


# END OF FILE
