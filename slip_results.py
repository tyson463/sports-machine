"""Deterministic settlement for the supported three-leg Sports Machine markets."""
import re
import unicodedata


WINNER_MARKETS = {"1x2", "moneyline", "match_winner", "fight_winner", "draw_no_bet"}
SPREAD_MARKETS = {
    "asian_handicap", "spread", "point_spread", "run_line",
    "puck_line", "game_handicap", "handicap",
}
TOTAL_MARKETS = {
    "totals", "game_totals", "match_totals", "total_games",
    "quarter_totals", "period_totals", "corners", "cards",
}


def normalize_name(value):
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = "".join(char for char in value if not unicodedata.combining(char))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value.casefold()).split())


def parse_final_score(event):
    if event.get("completed") is not True:
        return None
    scores = event.get("scores")
    if not isinstance(scores, list) or len(scores) < 2:
        return None
    by_name = {}
    for row in scores:
        if not isinstance(row, dict):
            return None
        try:
            value = int(row.get("score"))
        except (TypeError, ValueError):
            return None
        if value < 0:
            return None
        by_name[normalize_name(row.get("name"))] = value
    home = by_name.get(normalize_name(event.get("home_team")))
    away = by_name.get(normalize_name(event.get("away_team")))
    if home is None or away is None:
        return None
    return home, away


def settle_leg(leg, score):
    """Return WON/LOST/VOID/REVIEW using a confirmed final score tuple."""
    if score is None:
        return {"status": "PENDING", "reason": "No confirmed final score yet."}
    home_score, away_score = score
    market = str(leg.get("market") or "").strip().lower()
    selection = str(leg.get("selection") or "").strip()
    selected = normalize_name(selection)
    home = normalize_name(leg.get("participant_a") or leg.get("home_team"))
    away = normalize_name(leg.get("participant_b") or leg.get("away_team"))
    outcome = None

    def review(reason):
        return {
            "status": "REVIEW",
            "home_score": home_score,
            "away_score": away_score,
            "final_score_confirmed": True,
            "reason": reason,
        }

    if market in WINNER_MARKETS:
        if selected in {home, "home", "home team", "1", "player a", "side a"}:
            outcome = home_score > away_score
            if home_score == away_score and market == "draw_no_bet":
                return {"status": "VOID", "home_score": home_score, "away_score": away_score, "reason": "Draw; draw-no-bet selection void."}
        elif selected in {away, "away", "away team", "2", "player b", "side b"}:
            outcome = away_score > home_score
            if home_score == away_score and market == "draw_no_bet":
                return {"status": "VOID", "home_score": home_score, "away_score": away_score, "reason": "Draw; draw-no-bet selection void."}
        elif selected in {"draw", "tie", "x"}:
            outcome = home_score == away_score
        else:
            return review("Winner selection could not be matched to either participant.")
    elif market in SPREAD_MARKETS:
        if selected.startswith(home):
            chosen_margin = home_score - away_score
        elif selected.startswith(away):
            chosen_margin = away_score - home_score
        else:
            return review("Handicap selection could not be matched to a participant.")
        match = re.search(r"\(([+-]?\d+(?:\.\d+)?)\)", selection)
        if match:
            line = float(match.group(1))
        else:
            try:
                base_line = float(leg["point"])
            except (KeyError, TypeError, ValueError):
                return review("Handicap line is missing.")
            line = base_line if selected.startswith(home) else -base_line
        adjusted = chosen_margin + line
        if abs(adjusted) < 1e-9:
            return {"status": "VOID", "home_score": home_score, "away_score": away_score, "reason": "Handicap pushed; selection void."}
        outcome = adjusted > 0
    elif market in TOTAL_MARKETS:
        if selected not in {"over", "under", "o", "u"}:
            return review("Totals selection is not Over or Under.")
        try:
            point = float(leg["point"])
        except (KeyError, TypeError, ValueError):
            return review("Total line is missing.")
        total = home_score + away_score
        if total == point:
            return {"status": "VOID", "home_score": home_score, "away_score": away_score, "reason": "Total landed exactly on the line; selection void."}
        outcome = total > point if selected in {"over", "o"} else total < point
    elif market in {"both_teams_to_score"}:
        actual = home_score > 0 and away_score > 0
        if selected in {"yes", "y"}:
            outcome = actual
        elif selected in {"no", "n"}:
            outcome = not actual
        else:
            return review("Both-teams-to-score selection is not Yes or No.")
    elif market in {"double_chance"}:
        home_win, draw, away_win = home_score > away_score, home_score == away_score, away_score > home_score
        if selected in {"1x", "1 x", "home or draw"} or (home and home in selected and "draw" in selected):
            outcome = home_win or draw
        elif selected in {"12", "1 2", "home or away"}:
            outcome = home_win or away_win
        elif selected in {"x2", "x 2", "draw or away"} or (away and away in selected and "draw" in selected):
            outcome = draw or away_win
        else:
            return review("Double-chance selection could not be interpreted.")
    else:
        return review(f"Automatic settlement is not yet supported for market '{market}'.")

    return {
        "status": "WON" if outcome else "LOST",
        "home_score": home_score,
        "away_score": away_score,
        "final_score_confirmed": True,
        "reason": "Settled from the confirmed final score.",
    }


def summarize_slip(leg_results):
    statuses = [item.get("status") for item in leg_results]
    if len(statuses) != 3 or any(status in {"PENDING", None} for status in statuses):
        return "PENDING"
    if any(item.get("status") == "REVIEW" and not (item.get("final_score_confirmed") or item.get("manual_review_due")) for item in leg_results):
        return "PENDING"
    if "REVIEW" in statuses:
        return "REVIEW"
    if "LOST" in statuses:
        return "LOST"
    if all(status == "VOID" for status in statuses):
        return "VOID"
    return "WON"


def format_result_message(entry, leg_results):
    slip = entry["slip"]
    overall = summarize_slip(leg_results)
    lines = [
        "SPORTS MACHINE | FINAL SLIP RESULT",
        f"Slip #{slip.get('slip_number', '?')} | Result: {overall}",
        f"Original combined odds: {slip.get('combined_odds', 'n/a')}",
        "",
    ]
    for index, (leg, result) in enumerate(zip(slip["legs"], leg_results), 1):
        score = (
            f"{result['home_score']}-{result['away_score']}"
            if result.get("home_score") is not None and result.get("away_score") is not None
            else "Score unavailable"
        )
        lines.extend([
            f"{index}. {leg.get('participant_a')} vs {leg.get('participant_b')}",
            f"   Selection: {leg.get('market')} | {leg.get('selection')}",
            f"   Final score: {score} | {result.get('status', 'PENDING')}",
            *([f"   Note: {result['reason']}"] if result.get("status") == "REVIEW" and result.get("reason") else []),
            "",
        ])
    lines.append("Results are recorded from provider score data; disputed or unsupported markets are not guessed.")
    return "\n".join(lines)
