"""Poll completed event scores and publish one final Telegram result per slip."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path

from slip_results import (
    format_result_message, normalize_name, parse_final_score,
    settle_leg, summarize_slip,
)
from telegram_slip_publisher import _load_ledger, _save_ledger, _send
from the_odds_api import ProviderConfigurationError, ProviderRequestError, TheOddsApi


def _parse_time(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return None
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _find_score_event(leg, events):
    event_id = str(leg.get("event_id") or "")
    id_tail = event_id.split(":")[-1]
    direct = [
        event for event in events
        if isinstance(event, dict) and str(event.get("id") or "") in {event_id, id_tail}
    ]
    if len(direct) == 1:
        return direct[0], None
    if len(direct) > 1:
        return None, "More than one score record matched the fixture ID."

    home = normalize_name(leg.get("participant_a"))
    away = normalize_name(leg.get("participant_b"))
    kickoff = _parse_time(leg.get("kickoff"))
    if not home or not away or kickoff is None:
        return None, "Fixture identity or kickoff is incomplete."
    matches = []
    for event in events:
        if not isinstance(event, dict):
            continue
        if normalize_name(event.get("home_team")) != home:
            continue
        if normalize_name(event.get("away_team")) != away:
            continue
        start = _parse_time(event.get("commence_time"))
        if start is None or abs((start - kickoff).total_seconds()) > 6 * 3600:
            continue
        matches.append(event)
    if len(matches) == 1:
        return matches[0], None
    if len(matches) > 1:
        return None, "Multiple score records matched team names and kickoff."
    return None, None


def settle_ledger(ledger, mappings, adapter, *, token, chat_id, now=None):
    """Update per-leg results and send one result post after all three legs settle."""
    now = now or datetime.now(timezone.utc)
    competition_keys = {
        str(item.get("competition_id")): str(item.get("provider_sport_key"))
        for item in mappings
        if isinstance(item, dict) and item.get("competition_id") and item.get("provider_sport_key")
    }
    active = [
        entry for entry in ledger.get("published", [])
        if isinstance(entry, dict) and entry.get("slip")
        and not entry.get("result_notified")
    ]
    needed_keys = sorted({
        competition_keys.get(str(leg.get("competition_id")))
        for entry in active
        for leg in entry["slip"].get("legs", [])
        if leg.get("competition_id") and leg.get("sport")
        and leg.get("event_id")
        and competition_keys.get(str(leg.get("competition_id")))
    })
    score_events = {}
    fetch_errors = {}
    for sport_key in needed_keys:
        try:
            response = adapter.fetch_scores(sport_key=sport_key, days_from=3)
            score_events[sport_key] = response.get("events", [])
        except (ProviderRequestError, ValueError) as error:
            fetch_errors[sport_key] = str(error)

    report = {
        "status": "completed",
        "active_slips": len(active),
        "score_sport_requests": len(needed_keys),
        "score_request_errors": fetch_errors,
        "result_messages_sent": 0,
        "slips_pending": 0,
        "slips_completed": 0,
        "legacy_entries_skipped": 0,
    }
    changed = False
    for entry in active:
        slip = entry["slip"]
        legs = slip.get("legs", [])
        if len(legs) != 3:
            entry["settlement_status"] = "REVIEW"
            entry["settlement_note"] = "Archived slip does not contain exactly three legs."
            changed = True
            report["slips_pending"] += 1
            continue
        previous = entry.get("leg_results", [])
        results = []
        for index, leg in enumerate(legs):
            old = previous[index] if index < len(previous) and isinstance(previous[index], dict) else {}
            if old.get("status") in {"WON", "LOST", "VOID"}:
                results.append(old)
                continue
            sport_key = competition_keys.get(str(leg.get("competition_id")))
            if not sport_key or sport_key not in score_events:
                results.append({"status": "PENDING", "reason": "No score feed available for this competition."})
                continue
            event, match_error = _find_score_event(leg, score_events[sport_key])
            if match_error:
                results.append({"status": "REVIEW", "reason": match_error})
                continue
            score = parse_final_score(event) if event else None
            result = settle_leg(leg, score)
            if score is not None and event:
                result.update({
                    "score_event_id": event.get("id"),
                    "score_provider": "the_odds_api",
                    "score_observed_at": now.isoformat(),
                })
            results.append(result)

        entry["leg_results"] = results
        overall = summarize_slip(results)
        entry["settlement_status"] = overall
        entry["settlement_checked_at"] = now.isoformat()
        changed = True
        if overall == "PENDING":
            report["slips_pending"] += 1
            continue

        message = format_result_message(entry, results)
        message_id = _send(token, chat_id, message)
        entry["result_notified"] = True
        entry["result_message_id"] = message_id
        entry["result_notified_at"] = now.isoformat()
        report["result_messages_sent"] += 1
        report["slips_completed"] += 1

    if changed:
        _save_ledger(os.getenv("TELEGRAM_PUBLISHED_LEDGER", "telegram_published_slips.json"), ledger)
    if report["result_messages_sent"]:
        report["status"] = "results_published"
    elif report["slips_pending"]:
        report["status"] = "waiting_for_final_scores"
    return report


def main():
    ledger_path = Path(os.getenv("TELEGRAM_PUBLISHED_LEDGER", "telegram_published_slips.json"))
    report_path = Path(os.getenv("TELEGRAM_RESULTS_REPORT", "telegram_results_report.json"))
    report = {"status": "not_configured", "result_messages_sent": 0}
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    api_key = os.getenv("THE_ODDS_API_KEY", "").strip()
    raw_mappings = os.getenv("THE_ODDS_API_MAPPINGS", "[]")
    try:
        mappings = json.loads(raw_mappings)
        if not isinstance(mappings, list):
            raise ValueError("THE_ODDS_API_MAPPINGS must be a JSON list.")
        if not token or not chat_id or not api_key:
            report["message"] = "Telegram destination or score-provider credentials are not configured."
        else:
            ledger = _load_ledger(ledger_path)
            adapter = TheOddsApi(api_key=api_key)
            report = settle_ledger(ledger, mappings, adapter, token=token, chat_id=chat_id)
            report["status"] = report.get("status", "completed")
    except (ValueError, ProviderConfigurationError, OSError) as error:
        report.update(status="failed", message=str(error))
        report_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
        raise
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    print("Telegram results:", report["status"])
    print("Messages sent:", report.get("result_messages_sent", 0))
    return report


if __name__ == "__main__":
    main()
