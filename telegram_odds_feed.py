"""Publish the latest OddsPapi multi-sport bookmaker odds to the business Telegram chat.

This is a market-price bulletin, not a prediction or bet slip. Only fresh,
normalized OddsPapi quotes are sent; missing sports are never represented as
covered. Sports are rotated by the quota-aware provider sync.
"""
import json
import os
import sqlite3
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from sport_market_registry import COMPETITIONS, SPORTS

DB_PATH = os.getenv("SPORTS_MARKET_DB", "sports_market_data.sqlite3")
EAT = ZoneInfo("Africa/Nairobi")
FRESH_HOURS = int(os.getenv("ODDSPAPI_TELEGRAM_FRESH_HOURS", "48"))
MAX_EVENTS = int(os.getenv("ODDSPAPI_TELEGRAM_MAX_EVENTS", "80"))
TELEGRAM_LIMIT = 3900


def _parse_time(value):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Stored timestamps must include a timezone.")
    return parsed.astimezone(timezone.utc)


def _fetch_rows(connection, cutoff):
    return connection.execute(
        """
        WITH latest_event AS (
            SELECT event_id, provider, MAX(observed_at) AS observed_at
            FROM sport_event_observations
            GROUP BY event_id, provider
        ),
        latest_quote AS (
            SELECT event_id, market, selection, provider, bookmaker, point,
                   MAX(captured_at) AS captured_at
            FROM sport_market_quotes
            WHERE provider = 'oddspapi' AND captured_at >= ?
            GROUP BY event_id, market, selection, provider, bookmaker, point
        )
        SELECT q.event_id, q.competition_id, q.sport, q.market, q.selection,
               q.odds, q.bookmaker, q.point, q.captured_at, e.payload_json
        FROM sport_market_quotes q
        JOIN latest_quote l
          ON l.event_id = q.event_id
         AND l.market = q.market
         AND l.selection = q.selection
         AND l.provider = q.provider
         AND l.bookmaker = q.bookmaker
         AND l.point = q.point
         AND l.captured_at = q.captured_at
        JOIN latest_event le
          ON le.event_id = q.event_id AND le.provider = q.provider
        JOIN sport_event_observations e
          ON e.event_id = le.event_id
         AND e.provider = le.provider
         AND e.observed_at = le.observed_at
        WHERE q.provider = 'oddspapi'
        ORDER BY q.sport, q.event_id, q.market, q.selection, q.odds DESC
        """,
        (cutoff,),
    ).fetchall()


def _market_label(market):
    return {
        "1x2": "1X2",
        "moneyline": "Moneyline",
        "match_winner": "Match winner",
        "fight_winner": "Fight winner",
        "both_teams_to_score": "Both teams to score",
        "double_chance": "Double chance",
        "draw_no_bet": "Draw no bet",
        "totals": "Totals",
        "game_totals": "Game totals",
        "match_totals": "Match totals",
        "total_games": "Total games",
        "spread": "Spread",
        "point_spread": "Point spread",
        "asian_handicap": "Asian handicap",
        "handicap": "Handicap",
        "run_line": "Run line",
        "puck_line": "Puck line",
        "game_handicap": "Game handicap",
        "corners": "Corners",
        "cards": "Cards",
    }.get(market, market.replace("_", " ").title())


def _selection_label(selection, point):
    label = str(selection)
    if point not in (None, ""):
        try:
            number = float(point)
            point_text = str(int(number)) if number.is_integer() else f"{number:g}"
        except (TypeError, ValueError):
            point_text = str(point)
        label += " " + point_text
    return label


def build_messages(rows, now=None):
    now = now or datetime.now(timezone.utc)
    if not rows:
        return [], {"events": 0, "quotes": 0, "sports": []}

    events = {}
    prices = defaultdict(dict)
    latest_capture = None
    for row in rows:
        payload = json.loads(row["payload_json"])
        event_id = row["event_id"]
        event = events.setdefault(event_id, {
            "sport": row["sport"],
            "competition_id": row["competition_id"],
            "competition": COMPETITIONS.get(row["competition_id"], {}).get("name", row["competition_id"]),
            "a": payload.get("participant_a", "Unknown"),
            "b": payload.get("participant_b", "Unknown"),
            "start": payload.get("start_time"),
            "markets": defaultdict(list),
        })
        key = (row["market"], row["selection"], row["point"] or "")
        bucket = prices[event_id].setdefault(key, {"best": 0.0, "books": set()})
        bucket["best"] = max(bucket["best"], float(row["odds"]))
        if row["bookmaker"]:
            bucket["books"].add(row["bookmaker"])
        captured = _parse_time(row["captured_at"])
        latest_capture = captured if latest_capture is None else max(latest_capture, captured)

    for event_id, groups in prices.items():
        for (market, selection, point), price in groups.items():
            events[event_id]["markets"][market].append({
                "selection": _selection_label(selection, point),
                "odds": price["best"],
                "books": len(price["books"]),
            })

    ordered = sorted(
        events.values(),
        key=lambda item: _parse_time(item["start"]) if item["start"] else datetime.max.replace(tzinfo=timezone.utc),
    )[:MAX_EVENTS]
    sports = sorted({item["sport"] for item in ordered})
    lines = [
        "SPORTS MACHINE | ALL-SPORTS ODDS",
        "Source: OddsPapi · Decimal bookmaker prices",
        "Snapshot: " + (latest_capture.astimezone(EAT).strftime("%d %b %Y %H:%M EAT") if latest_capture else "unavailable"),
        f"Sports in this update: {len(sports)} · Fixtures: {len(ordered)}",
        "Coverage rotates across supported sports to respect provider request limits.",
        "",
    ]
    for sport in sports:
        sport_events = [item for item in ordered if item["sport"] == sport]
        lines.append("━━ " + SPORTS.get(sport, {}).get("name", sport.replace("_", " ").title()).upper() + " ━━")
        for event in sport_events:
            try:
                kickoff = _parse_time(event["start"]).astimezone(EAT).strftime("%d %b · %H:%M EAT")
            except (TypeError, ValueError):
                kickoff = "Kick-off unavailable"
            lines.append(f"{event['a']} vs {event['b']}")
            lines.append(f"{event['competition']} · {kickoff}")
            for market in sorted(event["markets"]):
                selections = sorted(event["markets"][market], key=lambda item: item["selection"])
                rendered = " | ".join(
                    f"{item['selection']} @{item['odds']:.2f}"
                    + (f" ({item['books']} books)" if item["books"] else "")
                    for item in selections
                )
                lines.append(f"{_market_label(market)}: {rendered}")
            lines.append("")

    lines.extend([
        "Prices are bookmaker markets, not predictions. Prices can move.",
        "Only sports and fixtures with fresh returned odds appear in this update.",
    ])
    # Chunk on line boundaries so every Telegram message remains below 4,096 chars.
    messages, current = [], ""
    for line in lines:
        candidate = (current + "\n" + line).strip("\n")
        if len(candidate) > TELEGRAM_LIMIT:
            if current.strip():
                messages.append(current)
            current = line
        else:
            current = candidate
    if current.strip():
        messages.append(current)
    return messages, {
        "events": len(ordered),
        "quotes": len(rows),
        "sports": sports,
        "captured_at": latest_capture.isoformat() if latest_capture else None,
    }


def _send(token, chat_id, message):
    payload = json.dumps({
        "chat_id": chat_id,
        "text": message,
        "disable_web_page_preview": True,
    }).encode()
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=25) as response:
        result = json.loads(response.read().decode())
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise RuntimeError("Telegram did not confirm the odds message.")
    return True


def main():
    report = {
        "provider": "oddspapi",
        "destination": "business_telegram",
        "status": "not_configured",
        "messages_sent": 0,
        "events": 0,
        "quotes": 0,
        "sports": [],
    }
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        report["message"] = "TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is not configured."
    elif not Path(DB_PATH).exists():
        report.update(status="no_local_market_database", message="Provider sync database was not created.")
    else:
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=FRESH_HOURS)).isoformat()
        with sqlite3.connect(DB_PATH) as connection:
            connection.row_factory = sqlite3.Row
            rows = _fetch_rows(connection, cutoff)
        messages, summary = build_messages(rows)
        report.update(summary)
        if not messages:
            report.update(status="no_fresh_odds", message="No fresh OddsPapi market quotes were available; nothing sent.")
        else:
            for message in messages:
                _send(token, chat_id, message)
                report["messages_sent"] += 1
            report.update(status="sent", message="Fresh multi-sport OddsPapi market prices sent to the business Telegram chat.")
    Path("telegram_odds_delivery.json").write_text(json.dumps(report, indent=2, sort_keys=True))
    print("Telegram odds delivery:", report["status"])
    print("Sports:", ", ".join(report.get("sports", [])) or "none")
    print("Fixtures:", report.get("events", 0), "| quotes:", report.get("quotes", 0), "| messages:", report["messages_sent"])
    if report["status"] in {"no_local_market_database"}:
        raise SystemExit(1)
    return report


if __name__ == "__main__":
    main()
