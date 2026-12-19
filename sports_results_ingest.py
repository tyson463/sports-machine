"""Collect completed multi-sport scores and persist source-attributed result observations.

This is a validation-data collector, not a betting or settlement authority. It
only records ESPN events marked completed with both final scores present and
matched to a known Sports Machine fixture by canonical ID or exact team-pair
plus kickoff proximity.
"""
from datetime import datetime, timedelta, timezone
import json
import os
import sys
import time

import httpx

from event_identity import _team_key, canonical_event_id
from espn_score_api import ESPN_LEAGUES, fetch_espn_scores


API_COMPETITION_KEYS = {
    "eng_premier_league": "soccer_epl",
    "eng_championship": "soccer_efl_champ",
    "esp_la_liga": "soccer_spain_la_liga",
    "ita_serie_a": "soccer_italy_serie_a",
    "ger_bundesliga": "soccer_germany_bundesliga",
    "fra_ligue_1": "soccer_france_ligue_one",
    "ned_eredivisie": "soccer_netherlands_eredivisie",
    "por_primeira_liga": "soccer_portugal_primeira_liga",
    "sco_premiership": "soccer_spl",
    "uefa_champions_league": "soccer_uefa_champs_league",
    "uefa_europa_league": "soccer_uefa_europa_league",
    "arg_primera": "soccer_argentina_primera_division",
    "usa_mls": "soccer_usa_mls",
    "jpn_j1": "soccer_japan_j_league",
    "sau_pro_league": "soccer_saudi_arabia_pro_league",
    "tur_super_lig": "soccer_turkey_super_league",
    "nba": "basketball_nba",
    "wnba": "basketball_wnba",
    "euroleague": "basketball_euroleague",
    "ncaa_mens": "basketball_ncaab",
    "ncaa_womens": "basketball_wncaab",
    "mlb": "baseball_mlb",
    "nhl": "icehockey_nhl",
    "nfl": "americanfootball_nfl",
}


def _parse_time(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _deduplicate_local_events(local_events):
    """Collapse repeated provider observations of the same canonical fixture.

    The candidate endpoint is observation-backed, so one real fixture may appear
    once per odds provider. Those rows share event_id and fixture identity; they
    must count as one match. Distinct event IDs are never collapsed, preserving
    ambiguity protection for genuine same-team rematches/doubleheaders.
    """
    grouped = {}
    for item in local_events:
        if not isinstance(item, dict):
            continue
        event = item.get("event") or {}
        event_id = str(item.get("event_id") or event.get("event_id") or "").strip()
        if not event_id:
            grouped.setdefault(("missing", id(item)), item)
            continue
        identity = (
            str(item.get("competition_id") or event.get("competition_id") or ""),
            str(item.get("sport") or event.get("sport") or ""),
            _team_key(event.get("participant_a", "")),
            _team_key(event.get("participant_b", "")),
            _parse_time(event.get("start_time")),
        )
        key = (event_id, identity)
        previous = grouped.get(key)
        if previous is None or str(item.get("observed_at") or "") > str(previous.get("observed_at") or ""):
            grouped[key] = item
    return list(grouped.values())


def _unmatched_reason(score_event, local_events, competition_id):
    scores = score_event.get("scores")
    if not isinstance(scores, list) or len(scores) != 2:
        return "invalid_score_payload"
    try:
        int(scores[0]["score"])
        int(scores[1]["score"])
    except (KeyError, TypeError, ValueError, IndexError):
        return "invalid_score_payload"
    home = str(score_event.get("home_team") or "").strip()
    away = str(score_event.get("away_team") or "").strip()
    if not home or not away:
        return "missing_team_names"
    kickoff = _parse_time(score_event.get("commence_time"))
    if kickoff is None:
        return "missing_kickoff"
    local_events = _deduplicate_local_events(local_events)
    pair = {_team_key(home), _team_key(away)}
    same_pair = []
    for item in local_events:
        if item.get("competition_id") != competition_id:
            continue
        event = item.get("event") or {}
        if {_team_key(event.get("participant_a", "")), _team_key(event.get("participant_b", ""))} == pair:
            same_pair.append(item)
    if not same_pair:
        return "no_local_team_pair"
    within_window = []
    for item in same_pair:
        local_start = _parse_time((item.get("event") or {}).get("start_time"))
        if local_start and abs(local_start - kickoff) <= timedelta(hours=6):
            within_window.append(item)
    if not within_window:
        return "kickoff_outside_6h"
    if len(within_window) > 1:
        return "ambiguous_local_fixtures"
    return "score_orientation_or_identity_mismatch"


def match_score_event(score_event, local_events, competition_id, sport):
    """Return one unambiguous local event and match method, or None."""
    if not isinstance(score_event, dict) or score_event.get("completed") is not True:
        return None
    scores = score_event.get("scores")
    if not isinstance(scores, list) or len(scores) != 2:
        return None
    home = str(score_event.get("home_team") or "").strip()
    away = str(score_event.get("away_team") or "").strip()
    kickoff = _parse_time(score_event.get("commence_time"))
    if not home or not away or kickoff is None:
        return None
    try:
        home_score, away_score = int(scores[0]["score"]), int(scores[1]["score"])
    except (KeyError, TypeError, ValueError, IndexError):
        return None
    if home_score < 0 or away_score < 0:
        return None

    local_events = _deduplicate_local_events(local_events)
    canonical_ids = set()
    for first, second in ((home, away), (away, home)):
        try:
            canonical_ids.add(
                canonical_event_id(sport, competition_id, first, second, kickoff.isoformat())
            )
        except ValueError:
            continue
    by_id = [
        item for item in local_events
        if item.get("event_id") in canonical_ids
        and item.get("competition_id") == competition_id
    ]
    if len(by_id) == 1:
        return by_id[0], "canonical_event_id", home_score, away_score, home, away
    if len(by_id) > 1:
        return None

    pair = {_team_key(home), _team_key(away)}
    matches = []
    for item in local_events:
        if item.get("competition_id") != competition_id or item.get("sport") != sport:
            continue
        event = item.get("event") or {}
        participant_a = str(event.get("participant_a") or "")
        participant_b = str(event.get("participant_b") or "")
        if {_team_key(participant_a), _team_key(participant_b)} != pair:
            continue
        local_start = _parse_time(event.get("start_time"))
        if local_start is None or abs(local_start - kickoff) > timedelta(hours=6):
            continue
        matches.append(item)
    if len(matches) != 1:
        return None
    return matches[0], "team_pair_and_kickoff", home_score, away_score, home, away


def build_result_observation(score_event, local_match, method, home_score, away_score, home, away, *, sport_key, source_url, observed_at):
    local_event = local_match.get("event") or {}
    participant_a = str(local_event.get("participant_a") or "")
    participant_b = str(local_event.get("participant_b") or "")
    home_key, away_key = _team_key(home), _team_key(away)
    if _team_key(participant_a) == home_key and _team_key(participant_b) == away_key:
        score_a, score_b = home_score, away_score
    elif _team_key(participant_a) == away_key and _team_key(participant_b) == home_key:
        score_a, score_b = away_score, home_score
    else:
        return None
    outcome = "a" if score_a > score_b else "b" if score_a < score_b else "draw"
    return {
        "event_id": local_match["event_id"],
        "competition_id": local_match["competition_id"],
        "sport": local_match["sport"],
        "provider": "espn",
        "provider_event_id": str(score_event.get("id") or ""),
        "start_time": str(local_event.get("start_time") or score_event.get("commence_time")),
        "participant_a": participant_a,
        "participant_b": participant_b,
        "score_a": score_a,
        "score_b": score_b,
        "outcome": outcome,
        "match_method": method,
        "observed_at": observed_at,
        "source_url": source_url,
        "source_sport_key": sport_key,
    }


def collect_result_observations(local_events, *, days_back=7, now=None, score_fetcher=fetch_espn_scores, client=None):
    """Fetch mapped ESPN scoreboards and match completed scores to stored fixtures."""
    if isinstance(days_back, bool) or not isinstance(days_back, int) or not 1 <= days_back <= 7:
        raise ValueError("days_back must be between 1 and 7")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(timezone.utc)

    by_competition = {}
    for item in local_events:
        event = item.get("event") or {}
        start = _parse_time(event.get("start_time"))
        if start is None or not now - timedelta(days=days_back) <= start <= now:
            continue
        competition_id = str(item.get("competition_id") or "")
        sport_key = API_COMPETITION_KEYS.get(competition_id)
        if sport_key and sport_key in ESPN_LEAGUES:
            by_competition.setdefault(competition_id, {"sport_key": sport_key, "sport": item.get("sport"), "events": []})["events"].append(item)

    results = []
    report = {
        "competitions_checked": 0,
        "scoreboards_fetched": 0,
        "completed_score_events": 0,
        "matched_results": 0,
        "unmatched_completed": 0,
        "ambiguous_or_invalid": 0,
        "unmatched_by_reason": {},
        "unmatched_samples": [],
        "provider_errors": [],
    }
    for competition_id, group in sorted(by_competition.items()):
        report["competitions_checked"] += 1
        try:
            feed = score_fetcher(
                sport_key=group["sport_key"],
                days_from=days_back,
                now=now,
                client=client,
            )
            report["scoreboards_fetched"] += 1
        except Exception as error:
            report["provider_errors"].append({
                "competition_id": competition_id,
                "sport_key": group["sport_key"],
                "error": str(error)[:300],
            })
            continue

        for score_event in feed.get("events", []):
            if not isinstance(score_event, dict) or score_event.get("completed") is not True:
                continue
            report["completed_score_events"] += 1
            match = match_score_event(
                score_event, group["events"], competition_id, group["sport"],
            )
            if match is None:
                report["unmatched_completed"] += 1
                reason = _unmatched_reason(score_event, group["events"], competition_id)
                report["unmatched_by_reason"][reason] = report["unmatched_by_reason"].get(reason, 0) + 1
                if reason in {
                    "invalid_score_payload", "missing_team_names", "missing_kickoff",
                    "ambiguous_local_fixtures", "score_orientation_or_identity_mismatch",
                }:
                    report["ambiguous_or_invalid"] += 1
                if len(report["unmatched_samples"]) < 20:
                    report["unmatched_samples"].append({
                        "competition_id": competition_id,
                        "sport_key": group["sport_key"],
                        "provider_event_id": str(score_event.get("id") or ""),
                        "home_team": score_event.get("home_team"),
                        "away_team": score_event.get("away_team"),
                        "commence_time": score_event.get("commence_time"),
                        "reason": reason,
                    })
                continue
            local_match, method, home_score, away_score, home, away = match
            result = build_result_observation(
                score_event, local_match, method, home_score, away_score, home, away,
                sport_key=group["sport_key"],
                source_url=feed.get("source_url", ""),
                observed_at=feed.get("fetched_at", now.isoformat()),
            )
            if result is None or not result["provider_event_id"]:
                report["ambiguous_or_invalid"] += 1
                continue
            results.append(result)
            report["matched_results"] += 1

    # One provider event may appear more than once in an alternate scoreboard response.
    unique = {}
    for result in results:
        key = (result["event_id"], result["provider_event_id"], result["score_a"], result["score_b"])
        unique[key] = result
    report["matched_results"] = len(unique)
    return list(unique.values()), report


def _post_results_with_retry(client, url, payload, headers, *, attempts=5):
    """Retry transient writes; the ingestion endpoint is idempotent by provider event and score."""
    transient_statuses = {408, 425, 429, 500, 502, 503, 504}
    last_error = None
    for attempt in range(attempts):
        try:
            response = client.post(
                url, json=payload, headers=headers, timeout=60.0,
            )
            if response.status_code in transient_statuses and attempt + 1 < attempts:
                time.sleep(min(2 ** attempt, 20))
                continue
            response.raise_for_status()
            return response.json()
        except httpx.RequestError as error:
            last_error = error
            if attempt + 1 < attempts:
                time.sleep(min(2 ** attempt, 20))
                continue
            raise
    raise RuntimeError("result ingestion write failed after retries: " + str(last_error))


def ingest_results(*, api_url, token, days_back=7, now=None, client=None, score_fetcher=fetch_espn_scores):
    """Discover recent fixtures, fetch completed ESPN scores, and ingest them in bounded batches."""
    if not api_url or not token:
        raise ValueError("SPORTS_MACHINE_API_URL and SPORTS_MACHINE_INGEST_TOKEN are required")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(timezone.utc)
    owns_client = client is None
    client = client or httpx.Client(timeout=90.0)
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    base = api_url.rstrip("/")
    try:
        response = None
        last_error = None
        for attempt in range(5):
            try:
                response = client.get(
                    f"{base}/sports/data/results/candidates",
                    params={"days_back": days_back, "limit": 5000},
                    headers=headers,
                    timeout=90.0,
                )
                if response.status_code in {404, 408, 422, 425, 429, 500, 502, 503, 504}:
                    last_error = RuntimeError(f"result candidate API not ready: HTTP {response.status_code}")
                    if attempt < 4:
                        time.sleep(15)
                        continue
                response.raise_for_status()
                break
            except httpx.RequestError as error:
                last_error = error
                if attempt < 4:
                    time.sleep(15)
                    continue
                raise
        if response is None:
            raise RuntimeError(f"result candidate API unavailable: {last_error}")
        candidates_payload = response.json()
        local_events = candidates_payload.get("events")
        if not isinstance(local_events, list):
            raise RuntimeError("Result candidate API returned no events list.")

        results, report = collect_result_observations(
            local_events, days_back=days_back, now=now,
            score_fetcher=score_fetcher, client=client,
        )
        receipts = []
        for start in range(0, len(results), 200):
            batch = results[start:start + 200]
            receipt = _post_results_with_retry(
                client,
                f"{base}/sports/data/ingest/results",
                {"results": batch},
                headers,
            )
            receipts.append(receipt)

        report.update({
            "status": (
                "error" if report["provider_errors"] and report["scoreboards_fetched"] == 0
                else "partial" if report["provider_errors"]
                else "completed"
            ),
            "candidate_events": len(local_events),
            "results_prepared": len(results),
            "results_inserted": sum(int(item.get("inserted", 0) or 0) for item in receipts),
            "results_replayed": sum(int(item.get("replayed", 0) or 0) for item in receipts),
            "ingest_receipts": receipts,
            "generated_at": now.isoformat(),
        })
        return report
    finally:
        if owns_client:
            client.close()


def main():
    api_url = os.getenv("SPORTS_MACHINE_API_URL", "").strip()
    token = os.getenv("SPORTS_MACHINE_INGEST_TOKEN", "").strip()
    try:
        report = ingest_results(api_url=api_url, token=token, days_back=7)
    except Exception as error:
        print(json.dumps({"status": "error", "error": str(error)}, indent=2))
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] in {"completed", "partial"} else 1


if __name__ == "__main__":
    sys.exit(main())
