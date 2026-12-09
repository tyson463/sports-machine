"""Publish curated, exactly-three-leg Sports Machine proposals to Telegram.

This publisher deliberately rejects any proposal that is not exactly three legs.
It never publishes raw provider odds and never places bets.
"""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import urllib.error
import urllib.request


def _utc(value):
    if not value:
        return "Not supplied"
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return "Not supplied"
        return parsed.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (TypeError, ValueError):
        return "Not supplied"


def _parse_aware_time(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return None
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _validate_slip_for_publish(slip, *, now=None, max_age_minutes=15,
                               kickoff_buffer_minutes=5):
    """Fail closed on stale prices, started/near-start events, or duplicate fixtures."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Publication clock must be timezone-aware.")
    now = now.astimezone(timezone.utc)
    legs = slip.get("legs")
    if not isinstance(legs, list) or len(legs) != 3 or slip.get("leg_count") != 3:
        raise ValueError("Only slips containing exactly three legs may be published.")

    cutoff = now - timedelta(minutes=max_age_minutes)
    kickoff_floor = now + timedelta(minutes=kickoff_buffer_minutes)
    event_ids = []
    for leg in legs:
        event_id = leg.get("event_id")
        if not event_id:
            raise ValueError("A leg is missing its provider fixture ID.")
        event_ids.append(str(event_id))
        checked_at = _parse_aware_time(leg.get("price_checked_at"))
        kickoff = _parse_aware_time(leg.get("kickoff"))
        if checked_at is None or checked_at < cutoff or checked_at > now:
            raise ValueError("A leg has a missing, stale, or future price timestamp.")
        if kickoff is None or kickoff <= kickoff_floor:
            raise ValueError("A fixture has started or is too close to kickoff.")
    if len(set(event_ids)) != 3:
        raise ValueError("A slip must contain three distinct fixtures.")


def _format_slip(slip, generated_at):
    legs = slip.get("legs")
    if not isinstance(legs, list) or len(legs) != 3 or slip.get("leg_count") != 3:
        raise ValueError("Only slips containing exactly three legs may be published.")
    lines = [
        "SPORTS MACHINE | 3-LEG SLIP",
        f"Slip #{slip.get('slip_number', '?')}  •  Combined odds: {slip.get('combined_odds', 'n/a')}",
        f"Generated: {_utc(generated_at)}",
        "",
    ]
    for index, leg in enumerate(legs, 1):
        required = ("sport_name", "competition", "participant_a", "participant_b",
                    "market", "selection", "odds", "kickoff")
        if any(leg.get(key) in (None, "") for key in required):
            raise ValueError("A leg is missing required fixture, market, odds, or kickoff data.")
        line_markets = {
            "totals", "period_totals", "game_totals", "match_totals",
            "quarter_totals", "spread", "spreads", "handicap",
            "asian_handicap", "game_handicap", "point_spread",
            "puck_line", "run_line", "total_games",
        }
        if str(leg["market"]).lower() in line_markets and leg.get("point") is None:
            raise ValueError("A line-based market is missing its handicap/total point.")
        books = leg.get("bookmakers")
        if not isinstance(books, list) or not books:
            books_text = f"{leg.get('bookmaker_count', 0)} bookmaker(s); names unavailable"
        else:
            books_text = ", ".join(str(book) for book in books)
        lines.extend([
            f"{index}. {leg['sport_name']} | {leg['competition']}",
            f"   {leg['participant_a']} vs {leg['participant_b']}",
            f"   {leg['market']}: {leg['selection']}"
            + (f" (line {leg['point']})" if leg.get("point") is not None else "")
            + f" @ {leg['odds']}",
            f"   Kickoff: {_utc(leg['kickoff'])}",
            f"   Price checked: {_utc(leg.get('price_checked_at'))}",
            f"   Price sources: {books_text}",
            "",
        ])
    lines.extend([
        "Research proposal only • Human review required • No bets are placed.",
        "Odds are a multi-bookmaker snapshot, not a guarantee or validated prediction.",
    ])
    message = "\n".join(lines)
    if len(message) > 3900:
        raise ValueError("Slip message exceeds Telegram's safe message limit.")
    return message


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
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            result = json.loads(response.read().decode())
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"Telegram rejected the message (HTTP {error.code}).") from None
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise RuntimeError("Telegram did not confirm message delivery.")
    return result.get("result", {}).get("message_id")


def main():
    report = {
        "destination": "business_telegram",
        "status": "not_configured",
        "messages_sent": 0,
        "slips_available": 0,
        "slips_rejected_not_three_legs": 0,
        "slips_rejected_stale_or_invalid": 0,
        "message_ids": [],
        "run_id": os.getenv("GITHUB_RUN_ID", ""),
    }
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    source = Path(os.getenv("SLIPS_JSON", "automatic_multi_sport_slips.json"))
    report_path = Path(os.getenv("TELEGRAM_DELIVERY_REPORT", "telegram_slip_delivery.json"))
    try:
        if not token or not chat_id:
            report["message"] = "TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is not configured."
        elif not source.exists():
            report.update(status="missing_slip_data", message="Automatic slip JSON was not produced.")
            raise RuntimeError(report["message"])
        else:
            data = json.loads(source.read_text(encoding="utf-8"))
            slips = data.get("slips", [])
            if not isinstance(slips, list):
                raise ValueError("Slip response has an invalid slips collection.")
            report["slips_available"] = len(slips)
            publishable = []
            for slip in slips:
                legs = slip.get("legs") if isinstance(slip, dict) else None
                if not isinstance(legs, list) or len(legs) != 3 or slip.get("leg_count") != 3:
                    report["slips_rejected_not_three_legs"] += 1
                    continue
                try:
                    _validate_slip_for_publish(slip)
                except ValueError:
                    report["slips_rejected_stale_or_invalid"] += 1
                    continue
                publishable.append(slip)
            if not publishable:
                report.update(
                    status="no_qualifying_three_leg_slips",
                    message="No proposal passed exact-three-leg, distinct-fixture, fresh-price and future-kickoff checks; nothing was published.",
                )
            else:
                for slip in publishable:
                    message = _format_slip(slip, data.get("generated_at"))
                    message_id = _send(token, chat_id, message)
                    report["messages_sent"] += 1
                    if message_id is not None:
                        report["message_ids"].append(message_id)
                report.update(status="sent", message="Telegram confirmed each three-leg slip message.")
    except Exception as error:
        report.update(status="failed", message=str(error))
        report_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
        raise
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    print("Telegram slip delivery:", report["status"])
    print("Available:", report["slips_available"],
          "| rejected:", report["slips_rejected_not_three_legs"],
          "| sent:", report["messages_sent"])
    if report["status"] == "not_configured":
        raise SystemExit(report["message"])
    return report


if __name__ == "__main__":
    main()
