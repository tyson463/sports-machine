"""Append-only match-result observations with disagreement detection."""

import json
from datetime import datetime

from fixture_identity import fixture_identity


OUTCOMES = {"home", "draw", "away"}


def _timestamp(value):
    if not isinstance(value, str):
        raise ValueError("observed_at must be an ISO 8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError("Invalid observed_at timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("observed_at must include a timezone")
    return parsed.isoformat()


def initialize_results_tracker(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS result_observations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fixture_key TEXT NOT NULL,
            match_date TEXT NOT NULL,
            home TEXT NOT NULL,
            away TEXT NOT NULL,
            outcome TEXT NOT NULL,
            home_goals INTEGER,
            away_goals INTEGER,
            source TEXT NOT NULL,
            source_url TEXT,
            observed_at TEXT NOT NULL
        )
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_result_fixture
        ON result_observations(fixture_key)
    """)
    connection.commit()


def record_result(connection, *, match_date, home, away, outcome,
                  source, observed_at, home_goals=None, away_goals=None,
                  source_url=None):
    initialize_results_tracker(connection)
    if not isinstance(source, str) or not source.strip():
        raise ValueError("source is required")
    if outcome not in OUTCOMES:
        raise ValueError("outcome must be home, draw, or away")
    timestamp = _timestamp(observed_at)
    identity = fixture_identity(match_date, home, away)

    scores_supplied = home_goals is not None or away_goals is not None
    if scores_supplied:
        if (
            isinstance(home_goals, bool) or not isinstance(home_goals, int)
            or home_goals < 0 or isinstance(away_goals, bool)
            or not isinstance(away_goals, int) or away_goals < 0
        ):
            raise ValueError("Both scores must be non-negative integers")
        score_outcome = (
            "home" if home_goals > away_goals
            else "draw" if home_goals == away_goals else "away"
        )
        if score_outcome != outcome:
            raise ValueError("Outcome conflicts with the supplied score")

    fixture_key = json.dumps(identity, separators=(",", ":"))
    connection.execute(
        """INSERT INTO result_observations
        (fixture_key, match_date, home, away, outcome, home_goals, away_goals,
         source, source_url, observed_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (fixture_key, identity[0], home.strip(), away.strip(), outcome,
         home_goals, away_goals, source.strip(), source_url, timestamp),
    )
    connection.commit()
    return fixture_key


def result_status(connection, *, match_date, home, away):
    initialize_results_tracker(connection)
    fixture_key = json.dumps(
        fixture_identity(match_date, home, away), separators=(",", ":")
    )
    rows = connection.execute(
        """SELECT outcome, source, observed_at, home_goals, away_goals
        FROM result_observations WHERE fixture_key = ?
        ORDER BY observed_at, id""",
        (fixture_key,),
    ).fetchall()
    if not rows:
        return {"status": "PENDING", "outcome": None, "sources": [], "observations": 0}
    outcomes = {row["outcome"] for row in rows}
    scores = {
        (row["home_goals"], row["away_goals"])
        for row in rows
        if row["home_goals"] is not None and row["away_goals"] is not None
    }
    sources = sorted({row["source"] for row in rows})
    if len(outcomes) > 1 or len(scores) > 1:
        status, outcome = "DISPUTED", None
    elif len(sources) >= 2:
        status, outcome = "MULTI_SOURCE_AGREEMENT", rows[-1]["outcome"]
    else:
        status, outcome = "SINGLE_SOURCE", rows[-1]["outcome"]
    return {
        "status": status,
        "outcome": outcome,
        "score": list(next(iter(scores))) if len(scores) == 1 else None,
        "sources": sources,
        "observations": len(rows),
        "latest_observed_at": rows[-1]["observed_at"],
    }



def ingest_score_feed(connection, feed):
    """Persist completed score events from a normalized provider feed.

    Feed retrieval stays outside this function so callers can inspect/cache
    provider responses before choosing to write observations.
    """
    if not isinstance(feed, dict):
        raise ValueError("feed must be a dictionary")
    provider = feed.get("provider")
    sport_key = feed.get("sport_key")
    observed_at = feed.get("fetched_at")
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError("feed provider is required")
    if not isinstance(sport_key, str) or not sport_key.strip():
        raise ValueError("feed sport_key is required")
    _timestamp(observed_at)
    events = feed.get("events")
    if not isinstance(events, list):
        raise ValueError("feed events must be a list")

    counts = {"received": len(events), "recorded": 0, "skipped_incomplete": 0,
              "rejected": 0}
    source = f"{provider.strip().casefold()}:{sport_key.strip()}"
    for event in events:
        if not isinstance(event, dict) or event.get("completed") is not True:
            counts["skipped_incomplete"] += 1
            continue
        scores = event.get("scores")
        if not isinstance(scores, list) or len(scores) != 2:
            counts["skipped_incomplete"] += 1
            continue
        by_name = {}
        for item in scores:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                by_name = {}
                break
            by_name[item["name"]] = item.get("score")
        home = event.get("home_team")
        away = event.get("away_team")
        if not isinstance(home, str) or not isinstance(away, str):
            counts["rejected"] += 1
            continue
        try:
            home_goals = int(by_name[home])
            away_goals = int(by_name[away])
            kickoff = datetime.fromisoformat(
                str(event.get("commence_time", "")).replace("Z", "+00:00")
            )
            if kickoff.tzinfo is None or kickoff.utcoffset() is None:
                raise ValueError("kickoff timestamp must include timezone")
            outcome = (
                "home" if home_goals > away_goals
                else "draw" if home_goals == away_goals else "away"
            )
            record_result(
                connection,
                match_date=kickoff.date().isoformat(),
                home=home,
                away=away,
                outcome=outcome,
                source=source,
                observed_at=observed_at,
                home_goals=home_goals,
                away_goals=away_goals,
            )
            counts["recorded"] += 1
        except (KeyError, TypeError, ValueError):
            counts["rejected"] += 1
    return counts
