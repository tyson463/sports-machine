"""Poll completed event scores and publish one final Telegram result per slip."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path

from slip_results import (
    format_result_message, normalize_name, parse_final_score,
    settle_leg, summarize_slip,
)
from telegram_slip_publisher import _load_ledger, _save_ledger, _send
from the_odds_api import ProviderConfigurationError, ProviderRequestError, TheOddsApi
from espn_score_api import ESPNScoreFeedError, fetch_espn_scores


MAX_SCORE_SPORT_REQUESTS_PER_RUN = 5
RESULT_CHECK_AFTER_MINUTES = {
    "football": 120, "basketball": 150, "ice_hockey": 180,
    "baseball": 240, "american_football": 240, "cricket": 300,
    "tennis": 180, "mma": 240, "boxing": 240,
    "rugby_league": 150, "rugby_union": 150, "handball": 120,
}


def _parse_time(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return None
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _team_names_match(left, right):
    left = normalize_name(left)
    right = normalize_name(right)
    if not left or not right:
        return False
    if left == right:
        return True
    left_tokens = {token for token in left.split() if len(token) >= 3}
    right_tokens = {token for token in right.split() if len(token) >= 3}
    # Score providers often omit club prefixes/suffixes (e.g. "SK Sturm Graz"
    # vs "Sturm Graz"). Require all meaningful tokens from the shorter name.
    return bool(left_tokens and right_tokens) and (
        left_tokens.issubset(right_tokens) or right_tokens.issubset(left_tokens)
    )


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

    home = leg.get("participant_a")
    away = leg.get("participant_b")
    kickoff = _parse_time(leg.get("kickoff"))
    if not home or not away or kickoff is None:
        return None, "Fixture identity or kickoff is incomplete."
    matches = []
    for event in events:
        if not isinstance(event, dict):
            continue
        if not _team_names_match(home, event.get("home_team")):
            continue
        if not _team_names_match(away, event.get("away_team")):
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


def _manual_review_due(leg, now):
    kickoff = _parse_time(leg.get("kickoff"))
    return kickoff is not None and now - kickoff >= timedelta(hours=72)


def _fetch_scores_with_fallback(adapter, sport_key, *, days_from=3, now=None):
    """Use the paid score feed first, then ESPN's public scoreboard if it rejects access."""
    try:
        response = adapter.fetch_scores(sport_key=sport_key, days_from=days_from)
        response.setdefault("score_provider", "the_odds_api")
        return response
    except ProviderRequestError as primary_error:
        try:
            return fetch_espn_scores(
                sport_key=sport_key, days_from=days_from, now=now
            )
        except ESPNScoreFeedError as fallback_error:
            raise ProviderRequestError(
                "Primary score feed unavailable; ESPN fallback unavailable: "
                + str(fallback_error)
            ) from primary_error


def settle_ledger(ledger, mappings, adapter, *, token, chat_id, now=None):
    """Poll only likely-finished fixtures, rotating a bounded number of score feeds."""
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
    due_by_key = {}
    for entry in active:
        for index, leg in enumerate(entry["slip"].get("legs", [])):
            previous = entry.get("leg_results", [])
            old = previous[index] if index < len(previous) and isinstance(previous[index], dict) else {}
            if old.get("status") in {"WON", "LOST", "VOID"}:
                continue
            sport_key = competition_keys.get(str(leg.get("competition_id")))
            kickoff = _parse_time(leg.get("kickoff"))
            if not sport_key or kickoff is None:
                continue
            sport = str(leg.get("sport") or "").lower()
            wait_minutes = RESULT_CHECK_AFTER_MINUTES.get(sport, 180)
            if (now - kickoff).total_seconds() < wait_minutes * 60:
                continue
            last_checked = _parse_time(old.get("checked_at"))
            if last_checked and (now - last_checked).total_seconds() < 30 * 60:
                continue
            due_by_key.setdefault(sport_key, set()).add(sport_key)

    needed_keys = sorted(due_by_key)
    cursor = int(ledger.get("score_poll_cursor", 0) or 0)
    if needed_keys:
        cursor %= len(needed_keys)
        ordered_keys = needed_keys[cursor:] + needed_keys[:cursor]
    else:
        ordered_keys = []
    selected_keys = ordered_keys[:MAX_SCORE_SPORT_REQUESTS_PER_RUN]
    if needed_keys and len(needed_keys) > len(selected_keys):
        ledger["score_poll_cursor"] = (cursor + len(selected_keys)) % len(needed_keys)

    score_events = {}
    fetch_errors = {}
    score_feed_report = {}
    for sport_key in selected_keys:
        try:
            response = _fetch_scores_with_fallback(
                adapter, sport_key, days_from=3, now=now
            )
            events = response.get("events", [])
            score_events[sport_key] = events
            score_feed_report[sport_key] = {
                "provider": response.get("score_provider", response.get("provider", "unknown")),
                "event_count": len(events),
                "completed_count": sum(
                    1 for event in events
                    if isinstance(event, dict) and event.get("completed") is True
                ),
            }
        except (ProviderRequestError, ESPNScoreFeedError, ValueError) as error:
            fetch_errors[sport_key] = str(error)
            score_feed_report[sport_key] = {"provider": "unavailable", "error": str(error)}

    report = {
        "status": "completed",
        "active_slips": len(active),
        "score_sport_requests": len(selected_keys),
        "score_request_limit": MAX_SCORE_SPORT_REQUESTS_PER_RUN,
        "score_request_errors": fetch_errors,
        "score_feeds": score_feed_report,
        "result_messages_sent": 0,
        "slips_pending": 0,
        "slips_completed": 0,
        "legacy_entries_skipped": 0,
    }
    changed = bool(needed_keys and len(needed_keys) > len(selected_keys))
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
            kickoff = _parse_time(leg.get("kickoff"))
            sport = str(leg.get("sport") or "").lower()
            wait_minutes = RESULT_CHECK_AFTER_MINUTES.get(sport, 180)
            not_due = kickoff is None or (now - kickoff).total_seconds() < wait_minutes * 60
            if not_due:
                results.append(old or {
                    "status": "PENDING",
                    "reason": "Waiting for the expected event duration before requesting final scores.",
                })
                continue
            if not sport_key or sport_key not in score_events:
                if _manual_review_due(leg, now) and (not sport_key or sport_key in fetch_errors):
                    results.append({
                        "status": "REVIEW",
                        "manual_review_due": True,
                        "reason": "No verifiable score feed result was available within 72 hours; manual verification is required.",
                        "checked_at": now.isoformat(),
                    })
                    changed = True
                elif old:
                    results.append(old)
                else:
                    results.append({
                        "status": "PENDING",
                        "reason": fetch_errors.get(sport_key, "Score feed queued for a later poll."),
                        "checked_at": now.isoformat() if sport_key in fetch_errors else None,
                    })
                continue
            last_checked = _parse_time(old.get("checked_at"))
            if last_checked and (now - last_checked).total_seconds() < 30 * 60:
                results.append(old)
                continue
            event, match_error = _find_score_event(leg, score_events[sport_key])
            if match_error:
                if _manual_review_due(leg, now):
                    result = {"status": "REVIEW", "manual_review_due": True, "reason": match_error, "checked_at": now.isoformat()}
                else:
                    result = {"status": "PENDING", "reason": match_error, "checked_at": now.isoformat()}
                results.append(result)
                changed = True
                continue
            score = parse_final_score(event) if event else None
            if event and event.get("completed") is True and score is None:
                result = {
                    "status": "REVIEW",
                    "reason": "Provider marked the fixture complete but did not supply a usable final score.",
                    "final_score_confirmed": True,
                }
            elif score is None and _manual_review_due(leg, now):
                result = {
                    "status": "REVIEW",
                    "manual_review_due": True,
                    "reason": "No verifiable final score was returned within 72 hours; manual verification is required.",
                }
            else:
                result = settle_leg(leg, score)
            result["checked_at"] = now.isoformat()
            if score is not None and event:
                result.update({
                    "score_event_id": event.get("id"),
                    "score_provider": event.get("_score_provider", "the_odds_api"),
                    "score_observed_at": now.isoformat(),
                })
            results.append(result)
            changed = True

        overall = summarize_slip(results)
        if results != previous or entry.get("settlement_status") != overall:
            entry["leg_results"] = results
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
        # Persist each successful Telegram receipt immediately. If a later
        # message fails, earlier notifications will not be sent again next run.
        _save_ledger(os.getenv("TELEGRAM_PUBLISHED_LEDGER", "telegram_published_slips.json"), ledger)
        changed = False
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
    except (ValueError, ProviderConfigurationError, OSError, RuntimeError) as error:
        report.update(status="failed", result_messages_sent=report.get("result_messages_sent", 0), message=str(error))
        report_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
        raise
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    print("Telegram results:", report["status"])
    print("Messages sent:", report.get("result_messages_sent", 0))
    return report


if __name__ == "__main__":
    main()
