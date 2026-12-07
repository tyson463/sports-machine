import csv
import io
import os
from datetime import datetime

from picks_data import parse_date, read_text

CUTOFF = datetime(2021, 7, 1)

ODDS_PREFIXES = [
    "AvgC", "B365C", "PSC", "MaxC",
    "Avg", "B365", "P", "Max",
]

# league code -> (country name used in the files, display name)
EXTRA_LEAGUES = {
    "ROU": ("Romania", "Romania"),
    "AUT": ("Austria", "Austria"),
    "DNK": ("Denmark", "Denmark"),
    "NOR": ("Norway", "Norway"),
    "SWE": ("Sweden", "Sweden"),
    "FIN": ("Finland", "Finland"),
    "ARG": ("Argentina", "Argentina"),
    "BRA": ("Brazil", "Brazil"),
    "CHN": ("China", "China"),
    "IRL": ("Ireland", "Ireland"),
    "JPN": ("Japan", "Japan"),
    "MEX": ("Mexico", "Mexico"),
    "POL": ("Poland", "Poland"),
    "RUS": ("Russia", "Russia"),
    "SWZ": ("Switzerland", "Switzerland"),
    "USA": ("USA", "USA"),
}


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


def clock_of(row):
    clock = (row.get("Time") or "").strip()
    if len(clock) != 5 or clock[2] != ":":
        return "15:00"
    return clock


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

        matches.append({
            "date": date,
            "home_team": home,
            "away_team": away,
            "home_goals": home_goals,
            "away_goals": away_goals,
            "status": "completed",
            "kickoff": f"{date:%Y-%m-%d}T{clock_of(row)}:00+00:00",
            "result": result,
            "odds": pick_odds(row),
        })

    matches.sort(key=lambda m: m["date"])
    return matches


def load_extra_fixtures(path):
    fixtures = []
    by_country = {v[0]: k for k, v in EXTRA_LEAGUES.items()}
    text = read_text(path)

    for row in csv.DictReader(io.StringIO(text, newline="")):
        country = (row.get("Country") or "").strip()
        code = by_country.get(country)
        if code is None:
            continue

        date = parse_date(row.get("Date") or "")
        home = (row.get("Home") or "").strip()
        away = (row.get("Away") or "").strip()
        if date is None or not home or not away:
            continue

        fixtures.append({
            "league": code,
            "date": date,
            "home": home,
            "away": away,
            "kickoff": f"{date:%Y-%m-%d}T{clock_of(row)}:00+00:00",
            "odds": pick_odds(row),
        })

    return fixtures


def load_extra_results(folder="extra"):
    results = {}
    for code in EXTRA_LEAGUES:
        path = os.path.join(folder, f"{code}.csv")
        if not os.path.exists(path):
            continue
        for match in load_extra_matches(path):
            key = (
                f"{match['date']:%Y-%m-%d}",
                match["home_team"],
                match["away_team"],
            )
            results[key] = match["result"]
    return results


# END OF FILE
