import math

from elo import _clean_name

MIN_GAMES = 5
PRIOR_GAMES = 4
MAX_GOALS = 10
PROB_GAP = 0.15


def _poisson(k, mean):
    return math.exp(-mean) * mean ** k / math.factorial(k)


def _rows(history):
    rows = []
    for m in history:
        if m.get("status") != "completed":
            continue
        home = _clean_name(m.get("home_team"))
        away = _clean_name(m.get("away_team"))
        hg = m.get("home_goals")
        ag = m.get("away_goals")
        if home is None or away is None or home == away:
            continue
        if not isinstance(hg, (int, float)):
            continue
        if not isinstance(ag, (int, float)):
            continue
        rows.append((home, away, hg, ag))
    return rows


def challenger_probs(history, home_team, away_team):
    """Goal-based home/draw/away probabilities, or None if too little data."""
    rows = _rows(history)
    if not rows:
        return None

    league_home = sum(r[2] for r in rows) / len(rows)
    league_away = sum(r[3] for r in rows) / len(rows)
    league_avg = (league_home + league_away) / 2
    if league_avg <= 0:
        return None

    def strength(team):
        games = scored = conceded = 0
        for h, a, hg, ag in rows:
            if h == team:
                games += 1
                scored += hg
                conceded += ag
            elif a == team:
                games += 1
                scored += ag
                conceded += hg
        if games < MIN_GAMES:
            return None
        base = (games + PRIOR_GAMES) * league_avg
        attack = (scored + PRIOR_GAMES * league_avg) / base
        defence = (conceded + PRIOR_GAMES * league_avg) / base
        return attack, defence

    home = strength(_clean_name(home_team))
    away = strength(_clean_name(away_team))
    if home is None or away is None:
        return None

    exp_home = league_home * home[0] * away[1]
    exp_away = league_away * away[0] * home[1]

    win_home = draw = win_away = 0.0
    for i in range(MAX_GOALS + 1):
        p_i = _poisson(i, exp_home)
        for j in range(MAX_GOALS + 1):
            p = p_i * _poisson(j, exp_away)
            if i > j:
                win_home += p
            elif i == j:
                draw += p
            else:
                win_away += p

    total = win_home + draw + win_away
    return {
        "home": win_home / total,
        "draw": draw / total,
        "away": win_away / total,
    }


def challenge(history, home_team, away_team, pick, engine_prob=None):
    """Compare the challenger's view with the engine's pick."""
    probs = challenger_probs(history, home_team, away_team)
    if probs is None:
        return {"available": False, "agrees": None, "pick": None,
                "prob": None, "note": "Not enough history to challenge"}

    top = max(probs, key=probs.get)
    prob = probs.get(pick)
    agrees = top == pick

    if not agrees:
        note = "Challenger prefers " + top
    elif engine_prob is not None and abs(engine_prob - prob) > PROB_GAP:
        note = "Agrees on the pick but probabilities are far apart"
    else:
        note = "Challenger agrees"

    return {"available": True, "agrees": agrees, "pick": top,
            "prob": round(prob, 3) if prob is not None else None,
            "note": note}
