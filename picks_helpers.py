import csv

from picks_data import parse_date, read_odds

LEAGUES = {
    "E0": "Premier League",
    "D1": "Bundesliga",
    "SP1": "La Liga",
    "I1": "Serie A",
    "F1": "Ligue 1",
}


def side_name(key, home, away):
    if key == "home":
        return home
    if key == "away":
        return away
    return "Draw"


def load_fixtures(path):
    fixtures = []
    with open(path, newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            code = (row.get("Div") or "").strip()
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
    line = (
        f"- {LEAGUES[p['league']]}: {p['home']} v {p['away']} "
        f"({p['date']:%d/%m}) -> "
        f"{side_name(p['pick'], p['home'], p['away'])} "
        f"{p['top']:.0%} [{p['confidence']}] - {market}"
    )
    if reasons:
        line += f" ({reasons})"
    return line


# END OF FILE
