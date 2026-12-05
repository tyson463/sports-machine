import csv
import glob
import io
from datetime import datetime

MIN_GAMES = 3


def read_text(path):
    with open(path, "rb") as handle:
        raw = handle.read()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def parse_date(text):
    for fmt in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(text.strip(), fmt)
        except ValueError:
            continue
    return None


def read_odds(row):
    for prefix in ("B365", "Avg"):
        try:
            h = float(row[prefix + "H"])
            d = float(row[prefix + "D"])
            a = float(row[prefix + "A"])
        except (KeyError, TypeError, ValueError):
            continue
        if h > 1 and d > 1 and a > 1:
            return (h, d, a)
    return None


def odds_to_probs(odds):
    raw = [1 / o for o in odds]
    total = sum(raw)
    return {
        "home": raw[0] / total,
        "draw": raw[1] / total,
        "away": raw[2] / total,
    }


def load_matches():
    matches = []

    for path in sorted(glob.glob("data/*.csv")):
        text = read_text(path)
        for row in csv.DictReader(io.StringIO(text, newline="")):
            date = parse_date(row.get("Date") or "")
            home = (row.get("HomeTeam") or "").strip()
            away = (row.get("AwayTeam") or "").strip()

            try:
                home_goals = int(row["FTHG"])
                away_goals = int(row["FTAG"])
            except (KeyError, TypeError, ValueError):
                continue

            if date is None or not home or not away:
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
                "kickoff": date.strftime("%Y-%m-%dT15:00:00+00:00"),
                "result": result,
                "odds": read_odds(row),
            })

    matches.sort(key=lambda m: m["date"])
    return matches


# END OF FILE
