import csv
import io

from picks_data import parse_date, read_odds, read_text

LEAGUES = {
    "E0": "Premier League",
    "D1": "Bundesliga",
    "SP1": "La Liga",
    "I1": "Serie A",
    "F1": "Ligue 1",
    "N1": "Eredivisie",
    "B1": "Belgium",
    "P1": "Portugal",
    "T1": "Turkey",
    "G1": "Greece",
    "SC0": "Scottish Premiership",
    "EC": "Conference",
    "E2": "League One",
}

# Taken from the bands test on 8664 past matches in the top five leagues:
# (what the engine said, how often that really won)
CALIBRATION = [
    (0.40, 0.40),
    (0.47, 0.45),
    (0.53, 0.50),
    (0.57, 0.51),
    (0.65, 0.56),
    (0.74, 0.70),
    (0.84, 0.78),
]

TOP_TIER = 0.70


def honest_chance(raw):
    if raw <= CALIBRATION[0][0]:
        return raw
    if raw >= CALIBRATION[-1][0]:
        return CALIBRATION[-1][1]
    for (x1, y1), (x2, y2) in zip(CALIBRATION, CALIBRATION[1:]):
        if x1 <= raw <= x2:
            share = (raw - x1) / (x2 - x1)
            return y1 + share * (y2 - y1)
    return raw


def side_name(key, home, away):
    if key == "home":
        return home
    if key == "away":
        return away
    return "Draw"


def load_fixtures(path):
    fixtures = []
    text = read_text(path)
    for row in csv.DictReader(io.StringIO(text, newline="")):
        code = (row.get("Div") or row.get("\u00ef\u00bb\u00bfDiv") or "")
        code = code.strip()
        if code not in LEAGUES:
            continue
        date = parse_date(row.get("Date") or "")
        home = (row.get("HomeTeam") or "").strip()
        away = (row.get("AwayTeam") or "").strip()
        if date is None or not home or not away:
            continue
        clock = (row.get("Time") or "").strip()
        if len(clock) != 5 or clock[2] != ":":
            clock = "15:00"
        fixtures.append({
            "league": code,
            "date": date,
            "home": home,
            "away": away,
            "kickoff": f"{date:%Y-%m-%d}T{clock}:00+00:00",
            "odds": read_odds(row),
        })
    return fixtures


def describe(p):
    if p["market"] is None:
        market = "no odds"
    elif p["market"] == p["pick"]:
        market = "market agrees"
    else:
        market = "market prefers " + side_name(
            p["market"], p["home"], p["away"]
        )
    reasons = ", ".join(p["reasons"][:2])
    chance = honest_chance(p["top"])
    tier = " TOP TIER" if p["top"] >= TOP_TIER else ""
    line = (
        f"- {LEAGUES[p['league']]}: {p['home']} v {p['away']} "
        f"({p['date']:%d/%m}) -> "
        f"{side_name(p['pick'], p['home'], p['away'])} "
        f"~{chance:.0%} [{p['confidence']}]{tier} - {market}"
    )
    if reasons:
        line += f" ({reasons})"
    return line


# END OF FILE
