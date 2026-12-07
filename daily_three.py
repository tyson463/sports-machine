import csv
import glob
import os
from datetime import datetime, timezone

from win_mode import evaluate_win_mode

COUNT = 3
FIELDS = ["match_date", "league", "home", "away", "pick",
          "blend_prob", "odds", "reason"]


def to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def main():
    root = os.getcwd()
    files = sorted(glob.glob(os.path.join(root, "picks", "picks_*.csv")))
    if not files:
        print("No picks files found.")
        return

    latest = files[-1]
    today = datetime.now(timezone.utc).date().isoformat()
    chosen = []

    with open(latest, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if (row.get("match_date") or "") < today:
                continue
            prob = to_float(row.get("blend_prob"))
            result = evaluate_win_mode(
                row.get("pick"),
                row.get("confidence"),
                market=row.get("market_pick") or None,
                blend_pick=row.get("blend_pick"),
                blend_prob=prob,
                strict=True,
            )
            if result["approved"]:
                chosen.append((prob, row, result["reason"]))

    chosen.sort(key=lambda item: item[0], reverse=True)
    top = chosen[:COUNT]

    print("Daily Three for " + today + " (from " + os.path.basename(latest) + ")")
    if not top:
        print("No picks cleared strict win mode today.")
        return

    out_rows = []
    for prob, row, reason in top:
        side = row["pick"]
        odds = row["odds_home"] if side == "home" else row["odds_away"]
        team = row["home"] if side == "home" else row["away"]
        print("- " + row["match_date"] + " " + row["home"] + " v "
              + row["away"] + ": " + team + " to win, "
              + format(prob, ".0%") + ", odds " + str(odds or "n/a"))
        out_rows.append({
            "match_date": row["match_date"], "league": row["league"],
            "home": row["home"], "away": row["away"], "pick": side,
            "blend_prob": round(prob, 3), "odds": odds, "reason": reason,
        })

    if len(top) < COUNT:
        print("Only " + str(len(top)) + " cleared the bar. No forced picks.")

    os.makedirs(os.path.join(root, "daily_three"), exist_ok=True)
    out_path = os.path.join(root, "daily_three", "daily_three_" + today + ".csv")
    with open(out_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(out_rows)


if __name__ == "__main__":
    main()
