"""Backfill independent, odds-free score history from ESPN scoreboards.

This job creates canonical event records directly from completed ESPN events,
then stores their final scores. It deliberately does not require a bookmaker
fixture to exist and never reads odds or market quotes.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
import sys
import time

import httpx

from event_identity import canonical_event_id, _team_key
from espn_score_api import BASE_URL, ESPN_LEAGUES, _scoreboard_events
from sports_results_ingest import API_COMPETITION_KEYS, _parse_time
from sport_market_registry import COMPETITIONS


def _completed_records(score_event, *, competition_id, sport, observed_at, source_url):
    if not isinstance(score_event, dict) or score_event.get("completed") is not True:
        return None
    home = str(score_event.get("home_team") or "").strip()
    away = str(score_event.get("away_team") or "").strip()
    kickoff = _parse_time(score_event.get("commence_time"))
    scores = score_event.get("scores")
    if not home or not away or kickoff is None:
        return None
    home_key, away_key = _team_key(home), _team_key(away)
    if not home_key or not away_key or home_key == away_key:
        return None
    if not isinstance(scores, list) or len(scores) != 2:
        return None
    try:
        home_score, away_score = int(scores[0]["score"]), int(scores[1]["score"])
    except (KeyError, TypeError, ValueError, IndexError):
        return None
    if home_score < 0 or away_score < 0 or not str(score_event.get("id") or "").strip():
        return None
    try:
        event_id = canonical_event_id(sport, competition_id, home, away, kickoff.isoformat())
    except (TypeError, ValueError):
        # ESPN occasionally emits placeholder participant labels (for example,
        # "FC") that normalize to an empty canonical identity. Skip that event
        # rather than aborting the entire historical archive.
        return None
    event = {
        "event_id": event_id,
        "competition_id": competition_id,
        "sport": sport,
        "participant_a": home,
        "participant_b": away,
        "start_time": kickoff.isoformat(),
        "status": "finished",
        "provider": "espn_historical",
        "source_observed_at": kickoff.isoformat(),
    }
    outcome = "a" if home_score > away_score else "b" if home_score < away_score else "draw"
    result = {
        "event_id": event_id,
        "competition_id": competition_id,
        "sport": sport,
        "provider": "espn",
        "provider_event_id": str(score_event["id"]),
        "start_time": kickoff.isoformat(),
        "participant_a": home,
        "participant_b": away,
        "score_a": home_score,
        "score_b": away_score,
        "outcome": outcome,
        "match_method": "canonical_event_id",
        "observed_at": observed_at,
        "source_url": source_url,
        "source_sport_key": API_COMPETITION_KEYS.get(competition_id, ""),
    }
    return event, result


def _fetch_day(client, sport_key, day):
    candidates = ESPN_LEAGUES.get(sport_key) or []
    last_error = None
    saw_empty_success = False
    for sport_path, league in candidates:
        url = f"{BASE_URL}/{sport_path}/{league}/scoreboard"
        for attempt in range(3):
            try:
                response = client.get(
                    url,
                    params={"dates": day.strftime("%Y%m%d"), "limit": 500},
                    timeout=25.0,
                )
                if response.status_code == 429 or response.status_code >= 500:
                    if attempt < 2:
                        time.sleep(1.5 * (attempt + 1))
                        continue
                response.raise_for_status()
                events = _scoreboard_events(response.json())
                if any(event.get("completed") is True for event in events):
                    return events, url, None
                saw_empty_success = True
                last_error = None
                break
            except (httpx.HTTPError, ValueError, RuntimeError) as error:
                last_error = error
                break
    if saw_empty_success and last_error is None:
        return [], "", None
    return [], "", str(last_error or "No ESPN league mapping")


def _ensure_api_ready(client, base):
    """Wake the Render service immediately before writing historical batches."""
    last_error = None
    for attempt in range(8):
        try:
            response = client.get(base + "/docs", timeout=20.0)
            if getattr(response, "status_code", 200) == 200:
                return
            last_error = RuntimeError("production API readiness returned HTTP " + str(response.status_code))
        except httpx.RequestError as error:
            last_error = error
        if attempt < 7:
            time.sleep(min(5 * (attempt + 1), 20))
    raise RuntimeError("production API did not wake before historical ingestion: " + str(last_error))


def _post_batch_with_retry(client, url, payload, headers):
    """Retry transient Render wake-ups and gateway failures without dropping a batch."""
    last_error = None
    for attempt in range(8):
        try:
            response = client.post(url, json=payload, headers=headers, timeout=60.0)
            status = getattr(response, "status_code", 200)
            if status in {408, 425, 429, 500, 502, 503, 504} and attempt < 7:
                time.sleep(min(2 ** attempt, 30))
                continue
            response.raise_for_status()
            return response.json()
        except httpx.RequestError as error:
            last_error = error
            if attempt < 7:
                time.sleep(min(2 ** attempt, 30))
                continue
            raise
    raise RuntimeError("production ingestion batch failed after retries: " + str(last_error))


def backfill_history(*, api_url, token, days_back=180, competition_filter=None, now=None, client=None, pause_seconds=0.10):
    if not api_url or not token:
        raise ValueError("SPORTS_MACHINE_API_URL and SPORTS_MACHINE_INGEST_TOKEN are required")
    if isinstance(days_back, bool) or not isinstance(days_back, int) or not 1 <= days_back <= 365:
        raise ValueError("days_back must be an integer between 1 and 365")
    if isinstance(pause_seconds, bool) or not isinstance(pause_seconds, (int, float)) or pause_seconds < 0:
        raise ValueError("pause_seconds must be a non-negative number")
    if competition_filter is not None:
        competition_filter = str(competition_filter).strip().lower()
        if competition_filter in {"", "all"}:
            competition_filter = None
        elif (
            competition_filter not in API_COMPETITION_KEYS
            or competition_filter not in COMPETITIONS
            or API_COMPETITION_KEYS[competition_filter] not in ESPN_LEAGUES
        ):
            raise ValueError("competition_filter must be 'all' or a mapped ESPN competition_id")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(timezone.utc)
    observed_at = now.isoformat()
    base = api_url.rstrip("/")
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    owns_client = client is None
    client = client or httpx.Client(timeout=30.0)
    report = {
        "status": "running",
        "method": "espn_completed_scoreboard_historical_backfill",
        "odds_used": False,
        "market_quotes_used": False,
        "days_back": days_back,
        "competition_filter": competition_filter or "all",
        "competitions_checked": 0,
        "scoreboard_requests": 0,
        "completed_score_events": 0,
        "events_prepared": 0,
        "results_prepared": 0,
        "events_inserted": 0,
        "results_inserted": 0,
        "events_replayed": 0,
        "results_replayed": 0,
        "provider_errors": [],
        "generated_at": observed_at,
    }
    events_by_id = {}
    results_by_provider_id = {}
    last_api_keepalive = time.monotonic()
    try:
        for competition_id, sport_key in sorted(API_COMPETITION_KEYS.items()):
            if competition_filter and competition_id != competition_filter:
                continue
            if sport_key not in ESPN_LEAGUES or competition_id not in COMPETITIONS:
                continue
            report["competitions_checked"] += 1
            sport = COMPETITIONS[competition_id]["sport"]
            for offset in range(days_back, -1, -1):
                day = (now.date() - timedelta(days=offset))
                score_events, source_url, error = _fetch_day(client, sport_key, day)
                report["scoreboard_requests"] += 1
                if error:
                    report["provider_errors"].append({
                        "competition_id": competition_id,
                        "sport_key": sport_key,
                        "date": day.isoformat(),
                        "error": error[:240],
                    })
                else:
                    for score_event in score_events:
                        if not isinstance(score_event, dict) or score_event.get("completed") is not True:
                            continue
                        report["completed_score_events"] += 1
                        pair = _completed_records(
                            score_event, competition_id=competition_id, sport=sport,
                            observed_at=observed_at, source_url=source_url,
                        )
                        if pair is None:
                            continue
                        event, result = pair
                        events_by_id[event["event_id"]] = event
                        result_key = (result["event_id"], result["provider_event_id"])
                        previous = results_by_provider_id.get(result_key)
                        if previous is None or (
                            previous["score_a"], previous["score_b"]
                        ) == (result["score_a"], result["score_b"]):
                            results_by_provider_id[result_key] = result
                if time.monotonic() - last_api_keepalive >= 240:
                    try:
                        keepalive = client.get(base + "/docs", timeout=20.0)
                        if getattr(keepalive, "status_code", 200) == 200:
                            last_api_keepalive = time.monotonic()
                        else:
                            report.setdefault("api_keepalive_errors", []).append(
                                "HTTP " + str(keepalive.status_code) + " at " + day.isoformat()
                            )
                    except httpx.RequestError as error:
                        report.setdefault("api_keepalive_errors", []).append(
                            type(error).__name__ + " at " + day.isoformat()
                        )
                if pause_seconds:
                    time.sleep(pause_seconds)

        events = list(events_by_id.values())
        results = list(results_by_provider_id.values())
        report["events_prepared"] = len(events)
        report["results_prepared"] = len(results)

        _ensure_api_ready(client, base)
        for start in range(0, len(events), 200):
            receipt = _post_batch_with_retry(
                client,
                base + "/sports/data/ingest/events",
                {"events": events[start:start + 200]},
                headers,
            )
            report["events_inserted"] += int(receipt.get("inserted", 0) or 0)
            report["events_replayed"] += int(receipt.get("replayed", 0) or 0)

        for start in range(0, len(results), 200):
            receipt = _post_batch_with_retry(
                client,
                base + "/sports/data/ingest/results",
                {"results": results[start:start + 200]},
                headers,
            )
            report["results_inserted"] += int(receipt.get("inserted", 0) or 0)
            report["results_replayed"] += int(receipt.get("replayed", 0) or 0)

        report["status"] = "partial" if report["provider_errors"] else "completed"
        return report
    finally:
        if owns_client:
            client.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days-back", type=int, default=int(os.getenv("ESPN_HISTORY_DAYS_BACK", "180")))
    parser.add_argument(
        "--competition-id",
        default=os.getenv("ESPN_HISTORY_COMPETITION_ID", "all"),
        help="all or one mapped competition_id, e.g. euroleague",
    )
    args = parser.parse_args()
    try:
        report = backfill_history(
            api_url=os.getenv("SPORTS_MACHINE_API_URL", "").strip(),
            token=os.getenv("SPORTS_MACHINE_INGEST_TOKEN", "").strip(),
            days_back=args.days_back,
            competition_filter=args.competition_id,
        )
    except Exception as error:
        print(json.dumps({"status": "error", "error": str(error)}, indent=2))
        return 1
    output = os.getenv("ESPN_HISTORY_REPORT", "espn_history_backfill_report.json")
    with open(output, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
        handle.write("\n")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] in {"completed", "partial"} else 1


if __name__ == "__main__":
    sys.exit(main())
