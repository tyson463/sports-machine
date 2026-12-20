"""Measure recent-form diagnostics on a fresh ESPN historical sample.

Fetches completed scoreboards only, uses no odds or market quotes, and evaluates
each event strictly against earlier results from the same competition.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import time

import httpx

from espn_historical_backfill import _completed_records, _fetch_day
from independent_prediction_validation import evaluate_walk_forward
from sports_results_ingest import API_COMPETITION_KEYS
from espn_score_api import ESPN_LEAGUES
from sport_market_registry import COMPETITIONS


def collect_completed_results(*, days_back: int, now=None, pause_seconds: float = 0.03):
    if isinstance(days_back, bool) or not isinstance(days_back, int) or not 30 <= days_back <= 365:
        raise ValueError("days_back must be between 30 and 365")
    if pause_seconds < 0:
        raise ValueError("pause_seconds must be non-negative")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(timezone.utc)
    observed_at = now.isoformat()
    results_by_competition = {}
    scoreboard_requests = 0
    provider_errors = []
    completed_events_seen = 0

    with httpx.Client(timeout=25.0, headers={"Accept": "application/json"}) as client:
        for competition_id, sport_key in sorted(API_COMPETITION_KEYS.items()):
            if sport_key not in ESPN_LEAGUES or competition_id not in COMPETITIONS:
                continue
            competition_results = {}
            for offset in range(days_back, -1, -1):
                day = now.date() - timedelta(days=offset)
                score_events, source_url, error = _fetch_day(client, sport_key, day)
                scoreboard_requests += 1
                if error:
                    provider_errors.append({
                        "competition_id": competition_id,
                        "date": day.isoformat(),
                        "error": error[:200],
                    })
                else:
                    for score_event in score_events:
                        if not isinstance(score_event, dict) or score_event.get("completed") is not True:
                            continue
                        completed_events_seen += 1
                        pair = _completed_records(
                            score_event,
                            competition_id=competition_id,
                            sport=COMPETITIONS[competition_id]["sport"],
                            observed_at=observed_at,
                            source_url=source_url,
                        )
                        if pair is None:
                            continue
                        _, result = pair
                        key = (result["event_id"], result["provider_event_id"])
                        prior = competition_results.get(key)
                        if prior is None or (prior["score_a"], prior["score_b"]) == (
                            result["score_a"], result["score_b"]
                        ):
                            competition_results[key] = result
                if pause_seconds:
                    time.sleep(pause_seconds)
            results_by_competition[competition_id] = list(competition_results.values())

    return {
        "results_by_competition": results_by_competition,
        "scoreboard_requests": scoreboard_requests,
        "completed_events_seen": completed_events_seen,
        "provider_errors": provider_errors,
        "generated_at": observed_at,
    }


def run_measurement(*, days_back=180, min_team_matches=5, min_competition_results=20):
    collected = collect_completed_results(days_back=days_back)
    combined = [
        result
        for competition_results in collected["results_by_competition"].values()
        for result in competition_results
    ]
    overall = evaluate_walk_forward(
        combined,
        min_team_matches=min_team_matches,
        min_competition_results=min_competition_results,
    )
    by_competition = {}
    for competition_id, rows in sorted(collected["results_by_competition"].items()):
        if not rows:
            continue
        evaluation = evaluate_walk_forward(
            rows,
            min_team_matches=min_team_matches,
            min_competition_results=min_competition_results,
        )
        sport = COMPETITIONS[competition_id]["sport"]
        by_competition[competition_id] = {
            "sport": sport,
            "results_collected": len(rows),
            "events_considered": evaluation["events_considered"],
            "skipped": evaluation["skipped"],
            "signals": evaluation["recent_form_signal_evaluation"].get(sport, {}),
        }

    signal_totals = Counter()
    for sport_report in overall["recent_form_signal_evaluation"].values():
        for signal_type, metrics in sport_report.items():
            signal_totals[signal_type] += metrics["samples"]

    return {
        "status": "completed",
        "measurement": "chronological_out_of_sample_recent_form_signal_evaluation",
        "source": "ESPN completed scoreboards",
        "odds_used": False,
        "market_quotes_used": False,
        "lookback_days": days_back,
        "min_team_matches": min_team_matches,
        "min_competition_results": min_competition_results,
        "scoreboard_requests": collected["scoreboard_requests"],
        "completed_events_seen": collected["completed_events_seen"],
        "provider_error_count": len(collected["provider_errors"]),
        "provider_errors_sample": collected["provider_errors"][:25],
        "results_collected": len(combined),
        "competitions_with_results": sum(bool(rows) for rows in collected["results_by_competition"].values()),
        "overall_by_sport": overall["by_sport"],
        "signal_evaluation_by_sport": overall["recent_form_signal_evaluation"],
        "signal_samples_by_type": dict(signal_totals),
        "by_competition": by_competition,
        "method": overall["method"],
        "warning": (
            "ESPN coverage is limited to mapped competitions and may omit events. "
            "Signals are diagnostic; do not promote them into prediction or betting gates "
            "unless sample sizes and paired confidence intervals support it."
        ),
        "generated_at": collected["generated_at"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days-back", type=int, default=180)
    parser.add_argument("--output", default="recent-form-signal-validation.json")
    args = parser.parse_args()
    report = run_measurement(days_back=args.days_back)
    Path(args.output).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": report["status"],
        "lookback_days": report["lookback_days"],
        "scoreboard_requests": report["scoreboard_requests"],
        "results_collected": report["results_collected"],
        "competitions_with_results": report["competitions_with_results"],
        "provider_error_count": report["provider_error_count"],
        "signal_samples_by_type": report["signal_samples_by_type"],
        "output": args.output,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
