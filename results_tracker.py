"""Append-only match-result observations with disagreement detection."""

import json
from datetime import datetime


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
    if not all(isinstance(v, str) and v.strip()
               for v in (match_date, home, away, source)):
        raise ValueError("match_date, home, away, and source are required")
    if home.strip().casefold() == away.strip().casefold():
        raise ValueError("Home and away teams must be different")
    if outcome not in OUTCOMES:
        raise ValueError("outcome must be home, draw, or away")
    timestamp = _timestamp(observed_at)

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

    fixture = {
        "match_date": match_date,
        "home": home.strip(),
        "away": away.strip(),
    }
    fixture_key = json.dumps(fixture, sort_keys=True, separators=(",", ":"))
    connection.execute(
        """INSERT INTO result_observations
        (fixture_key, match_date, home, away, outcome, home_goals, away_goals,
         source, source_url, observed_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (fixture_key, match_date, home.strip(), away.strip(), outcome,
         home_goals, away_goals, source.strip(), source_url, timestamp),
    )
    connection.commit()
    return fixture_key


def result_status(connection, *, match_date, home, away):
    initialize_results_tracker(connection)
    fixture = {
        "match_date": match_date,
        "home": home.strip(),
        "away": away.strip(),
    }
    fixture_key = json.dumps(fixture, sort_keys=True, separators=(",", ":"))
    rows = connection.execute(
        """SELECT outcome, source, observed_at, home_goals, away_goals
        FROM result_observations WHERE fixture_key = ?
        ORDER BY observed_at, id""",
        (fixture_key,),
    ).fetchall()
    if not rows:
        return {"status": "PENDING", "outcome": None, "sources": [], "observations": 0}
    outcomes = {row["outcome"] for row in rows}
    sources = sorted({row["source"] for row in rows})
    if len(outcomes) > 1:
        status, outcome = "DISPUTED", None
    elif len(sources) >= 2:
        status, outcome = "MULTI_SOURCE_AGREEMENT", rows[-1]["outcome"]
    else:
        status, outcome = "SINGLE_SOURCE", rows[-1]["outcome"]
    return {
        "status": status,
        "outcome": outcome,
        "sources": sources,
        "observations": len(rows),
        "latest_observed_at": rows[-1]["observed_at"],
    }
