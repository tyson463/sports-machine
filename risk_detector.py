from elo import _clean_name
from fixture_congestion import analyze_fixture_congestion, parse_kickoff

FORM_GAMES = 5
POOR_FORM_POINTS = 4
STRONG_FORM_POINTS = 11
BUSY_WEEK = 3


def _form_points(history, team, target):
    clean = _clean_name(team)
    played = []
    for m in history:
        if m.get("status") != "completed":
            continue
        home = _clean_name(m.get("home_team"))
        away = _clean_name(m.get("away_team"))
        if clean not in (home, away):
            continue
        hg = m.get("home_goals")
        ag = m.get("away_goals")
        if not isinstance(hg, (int, float)):
            continue
        if not isinstance(ag, (int, float)):
            continue
        try:
            when = parse_kickoff(m.get("kickoff"))
        except ValueError:
            continue
        if when >= target:
            continue
        if hg == ag:
            pts = 1
        elif (hg > ag) == (home == clean):
            pts = 3
        else:
            pts = 0
        played.append((when, pts))
    played.sort()
    last = played[-FORM_GAMES:]
    if len(last) < FORM_GAMES:
        return None
    return sum(p for _, p in last)


def assess_risk(history, home_team, away_team, kickoff, pick):
    """Flag hidden dangers for the team picked to win."""
    if pick not in ("home", "away"):
        return {"level": "n/a", "flags": [],
                "note": "No outright pick to assess"}
    try:
        target = parse_kickoff(kickoff)
    except ValueError:
        return {"level": "unknown", "flags": [],
                "note": "Invalid kickoff time"}

    if pick == "home":
        picked, other = home_team, away_team
    else:
        picked, other = away_team, home_team

    flags = []
    try:
        mine = analyze_fixture_congestion(history, picked, kickoff)
    except (KeyError, ValueError):
        mine = None
    if mine:
        if mine["short_rest"]:
            flags.append("Short rest (" + str(mine["days_since_last_match"])
                         + " days)")
        if mine["matches_previous_7_days"] >= BUSY_WEEK:
            flags.append(str(mine["matches_previous_7_days"])
                         + " matches in the last 7 days")

    mine_pts = _form_points(history, picked, target)
    if mine_pts is not None and mine_pts <= POOR_FORM_POINTS:
        flags.append("Poor recent form (" + str(mine_pts)
                     + " of 15 points)")

    other_pts = _form_points(history, other, target)
    if other_pts is not None and other_pts >= STRONG_FORM_POINTS:
        flags.append("Opponent in strong form (" + str(other_pts)
                     + " of 15 points)")

    if not flags:
        level = "none"
    elif len(flags) == 1:
        level = "caution"
    else:
        level = "high"
    return {"level": level, "flags": flags,
            "note": "; ".join(flags) or "No hidden risks found"}
