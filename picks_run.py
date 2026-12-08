import csv
import os
from datetime import datetime, timedelta, timezone

from elo import build_elo_ratings
from match_engine import analyze_match
from picks_data import MIN_GAMES, load_matches, odds_to_probs
from picks_extra import (
    EXTRA_LEAGUES,
    load_extra_fixtures,
    load_extra_matches,
)
from picks_helpers import LEAGUES, describe, load_fixtures
from predictor import predict_match
from win_mode import evaluate_win_mode
from challenger import challenge
from risk_detector import assess_risk
from value_check import value_check
from model_version import VERSION as MODEL_VERSION
from draw_risk import draw_risk
from bad_day_detector import assess_bad_day
from trap_detector import assess_trap
from evidence_vault import append_snapshot, connect as connect_evidence_vault

TOP_COUNT = 20
ENGINE_SHARE = 0.25
MARKET_SHARE = 0.75

# Let describe() find the names of the extra leagues too.
for _code, _info in EXTRA_LEAGUES.items():
    LEAGUES[_code] = _info[1]

FIELDS = [
    "match_date", "league", "home", "away", "pick",
    "home_prob", "draw_prob", "away_prob",
    "confidence", "market_pick",
    "odds_home", "odds_draw", "odds_away",
    "blend_pick", "blend_prob",
    "win_approved", "win_reason",
    "challenger_pick", "challenger_prob", "challenger_agrees",
    "risk_level", "risk_flags", "trap_score", "trap_level", "trap_flags",
    "ev", "value_gap",
    "model_version",
    "draw_risk",
    "picked_at", "day_status", "day_flags",
]


def load_history(root, code):
    if code in EXTRA_LEAGUES:
        path = os.path.join(root, "extra", f"{code}.csv")
        if not os.path.exists(path):
            return None
        return load_extra_matches(path)

    folder = os.path.join(root, "leagues", code)
    if not os.path.isdir(folder):
        return None
    os.chdir(folder)
    try:
        return load_matches()
    finally:
        os.chdir(root)


def main():
    root = os.getcwd()
    os.makedirs(os.path.join(root, "picks"), exist_ok=True)
    now = datetime.now(timezone.utc)
    today = now.date()
    last_day = today + timedelta(days=3)

    fixtures_path = os.path.join(root, "fixtures.csv")
    if not os.path.exists(fixtures_path):
        print("No fixtures.csv found.")
        return

    def in_window(f):
        return today <= f["date"].date() <= last_day

    fixtures = [f for f in load_fixtures(fixtures_path) if in_window(f)]

    extra_path = os.path.join(root, "extra_fixtures.csv")
    if os.path.exists(extra_path):
        fixtures += [
            f for f in load_extra_fixtures(extra_path) if in_window(f)
        ]

    picks = []
    skipped = []
    warnings = []

    for code, name in LEAGUES.items():
        league_fixtures = [f for f in fixtures if f["league"] == code]
        if not league_fixtures:
            continue

        history = load_history(root, code)
        if history is None:
            warnings.append(f"{name}: no history folder")
            continue

        if not history:
            warnings.append(f"{name}: no history loaded")
            continue

        newest = max(m["date"] for m in history).date()
        if (today - newest).days > 21:
            warnings.append(
                f"{name}: newest result is {newest:%d/%m/%Y}, "
                f"history may be stale"
            )

        ratings = build_elo_ratings(history)

        for f in league_fixtures:
            report = analyze_match(
                history,
                f["home"],
                f["away"],
                f["kickoff"],
                ratings,
                [],
                [],
            )

            if (
                report["home_form"]["matches"] < MIN_GAMES
                or report["away_form"]["matches"] < MIN_GAMES
            ):
                skipped.append(
                    f"{f['home']} v {f['away']} (too little history)"
                )
                continue

            prediction = predict_match(report)
            probs = prediction["probabilities"]

            market = None
            blend_pick = prediction["pick"]
            blend_top = probs[blend_pick]
            if f["odds"]:
                book = odds_to_probs(f["odds"])
                market = max(book, key=book.get)
                mix = {
                    k: ENGINE_SHARE * probs[k] + MARKET_SHARE * book[k]
                    for k in probs
                }
                blend_pick = max(mix, key=mix.get)
                blend_top = mix[blend_pick]

            picks.append({
                "league": code,
                "date": f["date"],
                "kickoff": f["kickoff"],
                "history_count": len(history),
                "history_latest": newest.isoformat(),
                "home": f["home"],
                "away": f["away"],
                "pick": prediction["pick"],
                "top": probs[prediction["pick"]],
                "probs": probs,
                "confidence": prediction["confidence"],
                "market": market,
                "odds": f["odds"],
                "blend_pick": blend_pick,
                "blend_top": blend_top,
                "reasons": prediction["reasons"],
                "drawrisk": draw_risk(probs, f["odds"]),
                "value": value_check(
                    probs[prediction["pick"]], prediction["pick"],
                    f["odds"],
                ),
                "risk": assess_risk(
                    history, f["home"], f["away"],
                    f["kickoff"], prediction["pick"],
                ),
                "challenger": challenge(
                    history, f["home"], f["away"],
                    prediction["pick"], probs[prediction["pick"]],
                ),
                "win": evaluate_win_mode(
                    prediction["pick"], prediction["confidence"],
                    market=market, blend_pick=blend_pick,
                    blend_prob=blend_top, strict=True,
                ),
            })

    picks.sort(key=lambda p: p["top"], reverse=True)
    for p in picks:
        p["trap"] = assess_trap(
            risk=p["risk"],
            draw_risk=p["drawrisk"],
            challenger=p["challenger"],
            value=p["value"],
            market_available=bool(p["odds"]),
        )
    day_assessment = assess_bad_day(fixtures, picks, warnings)

    high = sum(1 for p in picks if p["confidence"] == "high")
    approved = sum(1 for p in picks if p["win"]["approved"])
    lines = [
        "# Sports Machine daily picks",
        "",
        f"Run date: {today:%d/%m/%Y}",
        f"Window: {today:%d/%m} to {last_day:%d/%m}",
        f"Fixtures found: {len(fixtures)}",
        f"Predicted: {len(picks)}",
        f"High confidence: {high}",
        f"Win mode approved: {approved}",
        f"Bad Day Detector: {day_assessment[\"classification\"]}",
        f"Day recommendation: {day_assessment[\"recommendation\"]}",
        "",
    ]

    for flag in day_assessment["flags"]:
        lines.append(f"DAY RISK: {flag}")
    if day_assessment["flags"]:
        lines.append("")

    for warning in warnings:
        lines.append(f"WARNING: {warning}")
    if warnings:
        lines.append("")

    lines.append(f"Strongest {TOP_COUNT} picks:")
    for p in picks[:TOP_COUNT]:
        lines.append(describe(p))
        lines.append(
            f"  Trap assessment: {p['trap']['level']} "
            f"({p['trap']['score']}/100)"
        )
        for flag in p["trap"]["flags"]:
            lines.append(f"    TRAP FLAG: {flag}")

    if len(picks) > TOP_COUNT:
        lines.append("")
        lines.append("Remaining picks:")
        for p in picks[TOP_COUNT:]:
            lines.append(describe(p))
            lines.append(
                f"  Trap assessment: {p['trap']['level']} "
                f"({p['trap']['score']}/100)"
            )
            for flag in p["trap"]["flags"]:
                lines.append(f"    TRAP FLAG: {flag}")

    if skipped:
        lines.append("")
        lines.append("Skipped:")
        for item in skipped:
            lines.append(f"- {item}")

    text = "\n".join(lines)
    print(text)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")

    out_path = os.path.join(root, "picks", f"picks_{today:%Y-%m-%d}.csv")

    rows = {}
    if os.path.exists(out_path):
        with open(out_path, newline="", encoding="utf-8") as handle:
            for old in csv.DictReader(handle):
                key = (old["match_date"], old["home"], old["away"])
                rows[key] = old

    stamp = now.strftime("%Y-%m-%d %H:%M UTC")
    evidence_db = connect_evidence_vault()
    try:
        for p in picks:
            odds = p["odds"] or ("", "", "")
            key = (f"{p['date']:%Y-%m-%d}", p["home"], p["away"])
            rows[key] = {
                "match_date": key[0],
                "league": p["league"],
                "home": p["home"],
                "away": p["away"],
                "pick": p["pick"],
                "home_prob": p["probs"]["home"],
                "draw_prob": p["probs"]["draw"],
                "away_prob": p["probs"]["away"],
                "confidence": p["confidence"],
                "market_pick": p["market"] or "",
                "odds_home": odds[0],
                "odds_draw": odds[1],
                "odds_away": odds[2],
                "blend_pick": p["blend_pick"],
                "blend_prob": round(p["blend_top"], 3),
                "win_approved": "yes" if p["win"]["approved"] else "no",
                "win_reason": p["win"]["reason"],
                "model_version": MODEL_VERSION,
                "draw_risk": p["drawrisk"]["level"],
                "risk_level": p["risk"]["level"],
                "risk_flags": "; ".join(p["risk"]["flags"]),
                "trap_score": p["trap"]["score"],
                "trap_level": p["trap"]["level"],
                "trap_flags": "; ".join(p["trap"]["flags"]),
                "ev": p["value"]["ev"] if p["value"]["ev"] is not None else "",
                "value_gap": (
                    p["value"]["gap"] if p["value"]["gap"] is not None else ""
                ),
                "challenger_pick": p["challenger"]["pick"] or "",
                "challenger_prob": (
                    p["challenger"]["prob"]
                    if p["challenger"]["prob"] is not None else ""
                ),
                "challenger_agrees": {True: "yes", False: "no", None: ""}[
                    p["challenger"]["agrees"]
                ],
                "picked_at": stamp,
                "day_status": day_assessment["classification"],
                "day_flags": "; ".join(day_assessment["flags"]),
            }

            fixture_source = "extra_fixtures.csv" if p["league"] in EXTRA_LEAGUES else "fixtures.csv"
            history_source = (
                f"extra/{p['league']}.csv"
                if p["league"] in EXTRA_LEAGUES
                else f"leagues/{p['league']}/data/*.csv"
            )
            append_snapshot(evidence_db, {
                "captured_at": now.isoformat(),
                "fixture": {
                    "date": key[0],
                    "kickoff": p["kickoff"],
                    "home": p["home"],
                    "away": p["away"],
                    "competition": LEAGUES.get(p["league"], p["league"]),
                },
                "model_version": MODEL_VERSION,
                "decision": {
                    "pick": p["pick"],
                    "probabilities": p["probs"],
                    "blend_pick": p["blend_pick"],
                    "blend_probability": round(p["blend_top"], 6),
                    "win_mode": p["win"],
                    "risk": p["risk"],
                    "draw_risk": p["drawrisk"],
                    "trap": p["trap"],
                    "value": p["value"],
                    "challenger": p["challenger"],
                    "day_status": day_assessment["classification"],
                    "day_flags": day_assessment["flags"],
                    "odds": p["odds"],
                },
                "source_evidence": [
                    {"name": "fixture_data", "source_reference": fixture_source,
                     "status": "unconfirmed"},
                    {"name": "historical_results", "source_reference": history_source,
                     "status": "unconfirmed"},
                ],
                "data_context": {
                    "historical_matches_used": p["history_count"],
                    "latest_historical_result_date": p["history_latest"],
                },
            })
    finally:
        evidence_db.close()

    def strength(row):
        try:
            return max(
                float(row["home_prob"]),
                float(row["draw_prob"]),
                float(row["away_prob"]),
            )
        except (KeyError, TypeError, ValueError):
            return 0.0

    ordered = sorted(rows.values(), key=strength, reverse=True)

    with open(out_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=FIELDS, restval="", extrasaction="ignore"
        )
        writer.writeheader()
        for row in ordered:
            writer.writerow(row)


if __name__ == "__main__":
    main()

# END OF FILE
