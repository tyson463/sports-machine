"""Append-only storage for normalized multi-sport provider observations.

Uses PostgreSQL when SPORTS_MARKET_DATABASE_URL or DATABASE_URL is configured;
otherwise retains the local SQLite backend for development and existing tests.
"""
import hashlib
import json
import os
import re
import sqlite3
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sports_data_contracts import validate_event_payload, validate_market_quote
from sport_market_registry import COMPETITIONS

DEFAULT_DB_PATH = os.getenv("SPORTS_MARKET_DB", "sports_market_data.sqlite3")


class PostgresConnection:
    """Small DB-API compatibility adapter for the existing SQLite-style callers."""

    dialect = "postgres"

    def __init__(self, raw_connection):
        self.raw = raw_connection

    def execute(self, sql, params=()):
        statement = sql.strip()
        ignore_insert = bool(re.match(r"INSERT\s+OR\s+IGNORE\s+INTO", statement, re.I))
        statement = re.sub(
            r"^INSERT\s+OR\s+IGNORE\s+INTO",
            "INSERT INTO",
            statement,
            flags=re.I,
        )
        statement = statement.replace("?", "%s")
        if ignore_insert:
            statement = statement.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
        return self.raw.execute(statement, params)

    def commit(self):
        self.raw.commit()

    def rollback(self):
        self.raw.rollback()

    def close(self):
        self.raw.close()


def connect(path=None):
    database_url = os.getenv("SPORTS_MARKET_DATABASE_URL") or os.getenv("DATABASE_URL")
    if database_url and path is None:
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as error:
            raise RuntimeError(
                "PostgreSQL is configured but psycopg is missing; install requirements.txt."
            ) from error
        raw = psycopg.connect(database_url, row_factory=dict_row, connect_timeout=10)
        connection = PostgresConnection(raw)
        initialize(connection)
        return connection

    connection = sqlite3.connect(path or DEFAULT_DB_PATH)
    connection.row_factory = sqlite3.Row
    initialize(connection)
    return connection


def initialize(connection):
    if getattr(connection, "dialect", "sqlite") == "postgres":
        connection.execute("""
            CREATE TABLE IF NOT EXISTS sport_event_observations (
                id BIGSERIAL PRIMARY KEY,
                event_id TEXT NOT NULL,
                competition_id TEXT NOT NULL,
                sport TEXT NOT NULL,
                provider TEXT NOT NULL,
                observed_at TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                CONSTRAINT uq_sport_event_observation
                    UNIQUE(event_id, provider, observed_at)
            )
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_sport_events_competition_time
            ON sport_event_observations(competition_id, observed_at)
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_sport_events_sport_time
            ON sport_event_observations(sport, observed_at)
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS sport_market_quotes (
                id BIGSERIAL PRIMARY KEY,
                event_id TEXT NOT NULL,
                competition_id TEXT NOT NULL,
                sport TEXT NOT NULL,
                market TEXT NOT NULL,
                selection TEXT NOT NULL,
                odds DOUBLE PRECISION NOT NULL,
                provider TEXT NOT NULL,
                bookmaker TEXT NOT NULL DEFAULT '',
                point TEXT NOT NULL DEFAULT '',
                captured_at TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                CONSTRAINT uq_sport_market_quote
                    UNIQUE(event_id, market, selection, provider, bookmaker, point, captured_at)
            )
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_sport_quotes_event_market_time
            ON sport_market_quotes(event_id, market, captured_at)
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_sport_quotes_sport_captured_at
            ON sport_market_quotes(sport, captured_at)
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS multi_sport_slip_snapshots (
                snapshot_id TEXT PRIMARY KEY,
                generated_at TEXT NOT NULL,
                status TEXT NOT NULL,
                slip_count INTEGER NOT NULL,
                payload_json TEXT NOT NULL
            )
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_slip_snapshots_generated
            ON multi_sport_slip_snapshots(generated_at)
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS sport_event_results (
                id BIGSERIAL PRIMARY KEY,
                event_id TEXT NOT NULL,
                competition_id TEXT NOT NULL,
                sport TEXT NOT NULL,
                provider TEXT NOT NULL,
                provider_event_id TEXT NOT NULL,
                start_time TEXT NOT NULL,
                participant_a TEXT NOT NULL,
                participant_b TEXT NOT NULL,
                score_a INTEGER NOT NULL,
                score_b INTEGER NOT NULL,
                outcome TEXT NOT NULL,
                match_method TEXT NOT NULL,
                observed_at TEXT NOT NULL,
                source_url TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                CONSTRAINT uq_sport_event_result
                    UNIQUE(event_id, provider, provider_event_id, score_a, score_b)
            )
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_sport_results_event_observed
            ON sport_event_results(event_id, observed_at)
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_sport_results_sport_observed
            ON sport_event_results(sport, observed_at)
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_sport_results_competition_start
            ON sport_event_results(sport, competition_id, start_time, observed_at, id)
        """)
        connection.commit()
        return

    connection.execute("""
        CREATE TABLE IF NOT EXISTS sport_event_observations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL,
            competition_id TEXT NOT NULL,
            sport TEXT NOT NULL,
            provider TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            UNIQUE(event_id, provider, observed_at)
        )
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_sport_events_competition_time
        ON sport_event_observations(competition_id, observed_at)
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_sport_events_sport_time
        ON sport_event_observations(sport, observed_at)
    """)

    quote_columns = {
        row["name"] for row in connection.execute(
            "PRAGMA table_info(sport_market_quotes)"
        ).fetchall()
    }
    if quote_columns and not {"bookmaker", "point"}.issubset(quote_columns):
        connection.execute("DROP INDEX IF EXISTS idx_sport_quotes_event_market_time")
        connection.execute(
            "ALTER TABLE sport_market_quotes RENAME TO sport_market_quotes_legacy"
        )
        connection.execute("""
            CREATE TABLE sport_market_quotes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL,
                competition_id TEXT NOT NULL,
                sport TEXT NOT NULL,
                market TEXT NOT NULL,
                selection TEXT NOT NULL,
                odds REAL NOT NULL,
                provider TEXT NOT NULL,
                bookmaker TEXT NOT NULL DEFAULT '',
                point TEXT NOT NULL DEFAULT '',
                captured_at TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                UNIQUE(event_id, market, selection, provider, bookmaker, point, captured_at)
            )
        """)
        connection.execute("""
            INSERT INTO sport_market_quotes
            (id, event_id, competition_id, sport, market, selection, odds,
             provider, bookmaker, point, captured_at, payload_json)
            SELECT id, event_id, competition_id, sport, market, selection, odds,
                   provider, '', '', captured_at, payload_json
            FROM sport_market_quotes_legacy
        """)
        connection.execute("DROP TABLE sport_market_quotes_legacy")
    else:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS sport_market_quotes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL,
                competition_id TEXT NOT NULL,
                sport TEXT NOT NULL,
                market TEXT NOT NULL,
                selection TEXT NOT NULL,
                odds REAL NOT NULL,
                provider TEXT NOT NULL,
                bookmaker TEXT NOT NULL DEFAULT '',
                point TEXT NOT NULL DEFAULT '',
                captured_at TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                UNIQUE(event_id, market, selection, provider, bookmaker, point, captured_at)
            )
        """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_sport_quotes_event_market_time
        ON sport_market_quotes(event_id, market, captured_at)
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_sport_quotes_sport_captured_at
        ON sport_market_quotes(sport, captured_at)
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS multi_sport_slip_snapshots (
            snapshot_id TEXT PRIMARY KEY,
            generated_at TEXT NOT NULL,
            status TEXT NOT NULL,
            slip_count INTEGER NOT NULL,
            payload_json TEXT NOT NULL
        )
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_slip_snapshots_generated
        ON multi_sport_slip_snapshots(generated_at)
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS sport_event_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL,
            competition_id TEXT NOT NULL,
            sport TEXT NOT NULL,
            provider TEXT NOT NULL,
            provider_event_id TEXT NOT NULL,
            start_time TEXT NOT NULL,
            participant_a TEXT NOT NULL,
            participant_b TEXT NOT NULL,
            score_a INTEGER NOT NULL,
            score_b INTEGER NOT NULL,
            outcome TEXT NOT NULL,
            match_method TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            source_url TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            UNIQUE(event_id, provider, provider_event_id, score_a, score_b)
        )
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_sport_results_event_observed
        ON sport_event_results(event_id, observed_at)
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_sport_results_sport_observed
        ON sport_event_results(sport, observed_at)
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_sport_results_competition_start
        ON sport_event_results(sport, competition_id, start_time, observed_at, id)
    """)
    connection.commit()


def record_event_result(connection, result, *, commit=True):
    """Append a verified completed-event score; exact score replays are idempotent."""
    if not isinstance(result, dict):
        raise ValueError("result must be an object")
    required = (
        "event_id", "competition_id", "sport", "provider", "provider_event_id",
        "start_time", "participant_a", "participant_b", "score_a", "score_b",
        "outcome", "match_method", "observed_at", "source_url",
    )
    missing = [name for name in required if result.get(name) is None]
    if missing:
        raise ValueError(f"result is missing required fields: {', '.join(missing)}")
    normalized = dict(result)
    for name in (
        "event_id", "competition_id", "sport", "provider", "provider_event_id",
        "start_time", "participant_a", "participant_b", "outcome",
        "match_method", "observed_at", "source_url",
    ):
        normalized[name] = str(normalized[name]).strip()
        if not normalized[name]:
            raise ValueError(f"result {name} must be a non-empty string")
    for name in ("score_a", "score_b"):
        value = normalized[name]
        if isinstance(value, bool):
            raise ValueError(f"result {name} must be a non-negative integer")
        try:
            value = int(value)
        except (TypeError, ValueError) as error:
            raise ValueError(f"result {name} must be a non-negative integer") from error
        if value < 0:
            raise ValueError(f"result {name} must be a non-negative integer")
        normalized[name] = value
    expected_outcome = (
        "a" if normalized["score_a"] > normalized["score_b"]
        else "b" if normalized["score_a"] < normalized["score_b"]
        else "draw"
    )
    if normalized["outcome"] != expected_outcome:
        raise ValueError("result outcome does not match the recorded scores")
    if normalized["match_method"] not in {"canonical_event_id", "team_pair_and_kickoff"}:
        raise ValueError("unsupported result match_method")

    encoded = json.dumps(normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    cursor = connection.execute("""
        INSERT OR IGNORE INTO sport_event_results
        (event_id, competition_id, sport, provider, provider_event_id, start_time,
         participant_a, participant_b, score_a, score_b, outcome, match_method,
         observed_at, source_url, payload_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        normalized["event_id"], normalized["competition_id"], normalized["sport"],
        normalized["provider"], normalized["provider_event_id"], normalized["start_time"],
        normalized["participant_a"], normalized["participant_b"], normalized["score_a"],
        normalized["score_b"], normalized["outcome"], normalized["match_method"],
        normalized["observed_at"], normalized["source_url"], encoded,
    ))
    if commit:
        connection.commit()
    row = connection.execute("""
        SELECT id FROM sport_event_results
        WHERE event_id = ? AND provider = ? AND provider_event_id = ?
          AND score_a = ? AND score_b = ?
    """, (
        normalized["event_id"], normalized["provider"], normalized["provider_event_id"],
        normalized["score_a"], normalized["score_b"],
    )).fetchone()
    return {"inserted": cursor.rowcount == 1, "result_id": row["id"]}


def list_event_results(connection, event_id=None, limit=1000):
    """Return immutable score observations, newest first."""
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 5000:
        raise ValueError("limit must be an integer between 1 and 5000")
    if event_id is None:
        rows = connection.execute("""
            SELECT * FROM sport_event_results
            ORDER BY observed_at DESC, id DESC LIMIT ?
        """, (limit,)).fetchall()
    else:
        rows = connection.execute("""
            SELECT * FROM sport_event_results
            WHERE event_id = ? ORDER BY observed_at DESC, id DESC LIMIT ?
        """, (str(event_id), limit)).fetchall()
    results = []
    for row in rows:
        item = dict(row)
        item["payload"] = json.loads(item.pop("payload_json"))
        results.append(item)
    return results



def list_event_results_for_competitions(connection, competitions, limit_per_competition=5000):
    """Load result history independently for each requested sport/competition.

    A global newest-N query lets high-volume competitions crowd out smaller
    leagues. This scoped loader gives each requested competition its own
    history budget so prediction coverage is not determined by global volume.
    """
    if not isinstance(limit_per_competition, int) or isinstance(limit_per_competition, bool) or not 1 <= limit_per_competition <= 5000:
        raise ValueError("limit_per_competition must be an integer between 1 and 5000")
    normalized = sorted({
        (str(sport or "").strip().lower(), str(competition or "").strip().lower())
        for sport, competition in competitions
        if str(sport or "").strip() and str(competition or "").strip()
    })
    results = []
    for sport, competition in normalized:
        rows = connection.execute("""
            SELECT * FROM sport_event_results
            WHERE sport = ? AND competition_id = ?
            ORDER BY start_time DESC, observed_at DESC, id DESC
            LIMIT ?
        """, (sport, competition, limit_per_competition)).fetchall()
        for row in rows:
            item = dict(row)
            item["payload"] = json.loads(item.pop("payload_json"))
            results.append(item)
    return results

def result_coverage_report(connection):
    """Summarize matched final scores and surface conflicting score variants."""
    rows = connection.execute("""
        SELECT sport, competition_id, provider,
               COUNT(DISTINCT event_id) AS event_count,
               COUNT(*) AS observation_count,
               MAX(observed_at) AS latest_observed_at
        FROM sport_event_results
        GROUP BY sport, competition_id, provider
        ORDER BY sport, competition_id, provider
    """).fetchall()
    totals = connection.execute("""
        SELECT COUNT(DISTINCT event_id) AS event_count,
               COUNT(*) AS observation_count,
               MAX(observed_at) AS latest_observed_at
        FROM sport_event_results
    """).fetchone()
    variants = connection.execute("""
        SELECT COUNT(*) AS event_count FROM (
            SELECT event_id
            FROM sport_event_results
            GROUP BY event_id
            HAVING COUNT(DISTINCT CAST(score_a AS TEXT) || ':' || CAST(score_b AS TEXT)) > 1
        ) result_variants
    """).fetchone()["event_count"]
    return {
        "event_count": totals["event_count"],
        "observation_count": totals["observation_count"],
        "score_variant_event_count": variants,
        "latest_observed_at": totals["latest_observed_at"],
        "by_sport_competition_provider": [dict(row) for row in rows],
        "warning": "Score observations are source-attributed; conflicting score variants require review.",
    }


def list_recent_event_observations(connection, since, limit=2000):
    """Return the latest provider observation for each recently seen event."""
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 5000:
        raise ValueError("limit must be an integer between 1 and 5000")
    rows = connection.execute("""
        SELECT event_id, competition_id, sport, provider, observed_at, payload_json
        FROM (
            SELECT event_id, competition_id, sport, provider, observed_at, payload_json,
                   ROW_NUMBER() OVER (
                       PARTITION BY event_id ORDER BY observed_at DESC, id DESC
                   ) AS row_number
            FROM sport_event_observations
            WHERE observed_at >= ?
        ) latest
        WHERE row_number = 1
        ORDER BY observed_at DESC
        LIMIT ?
    """, (str(since), limit)).fetchall()
    return [
        {
            "event_id": row["event_id"],
            "competition_id": row["competition_id"],
            "sport": row["sport"],
            "provider": row["provider"],
            "observed_at": row["observed_at"],
            "event": json.loads(row["payload_json"]),
        }
        for row in rows
    ]


def record_event(connection, event, *, commit=True, return_id=True):
    """Append a validated event observation; exact replay is idempotent.

    Set return_id=False for bulk ingestion paths that only need insert/replay
    counts; this avoids an additional database round trip per event.
    """
    normalized = validate_event_payload(event)
    provider = normalized.get("provider")
    observed_at = normalized.get("source_observed_at")
    if not provider or not observed_at:
        raise ValueError("event observations require provider and source_observed_at")
    cursor = connection.execute("""
        INSERT OR IGNORE INTO sport_event_observations
        (event_id, competition_id, sport, provider, observed_at, payload_json)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (
        normalized["event_id"], normalized["competition_id"], normalized["sport"],
        provider, observed_at, json.dumps(normalized, sort_keys=True, separators=(",", ":")),
    ))
    if commit:
        connection.commit()
    inserted = cursor.rowcount == 1
    if not return_id:
        return {"inserted": inserted}
    row = connection.execute(
        "SELECT id FROM sport_event_observations WHERE event_id = ? AND provider = ? AND observed_at = ?",
        (normalized["event_id"], provider, observed_at),
    ).fetchone()
    return {"inserted": inserted, "observation_id": row["id"]}


def record_market_quote(connection, quote, *, commit=True, return_id=True):
    """Append a validated market quote; exact replay is idempotent."""
    normalized = validate_market_quote(quote)
    bookmaker = normalized.get("bookmaker") or ""
    point = "" if normalized.get("point") is None else format(normalized["point"], ".12g")
    cursor = connection.execute("""
        INSERT OR IGNORE INTO sport_market_quotes
        (event_id, competition_id, sport, market, selection, odds, provider,
         bookmaker, point, captured_at, payload_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        normalized["event_id"], normalized["competition_id"], normalized["sport"],
        normalized["market"], normalized["selection"], normalized["odds"],
        normalized["provider"], bookmaker, point, normalized["captured_at"],
        json.dumps(normalized, sort_keys=True, separators=(",", ":")),
    ))
    if commit:
        connection.commit()
    inserted = cursor.rowcount == 1
    if not return_id:
        return {"inserted": inserted}
    row = connection.execute(
        """SELECT id FROM sport_market_quotes
        WHERE event_id = ? AND market = ? AND selection = ? AND provider = ?
        AND bookmaker = ? AND point = ? AND captured_at = ?""",
        (
            normalized["event_id"], normalized["market"], normalized["selection"],
            normalized["provider"], bookmaker, point, normalized["captured_at"],
        ),
    ).fetchone()
    return {"inserted": inserted, "quote_id": row["id"]}


def list_event_observations(connection, event_id, limit=100):
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 1000:
        raise ValueError("limit must be an integer between 1 and 1000")
    rows = connection.execute("""
        SELECT * FROM sport_event_observations
        WHERE event_id = ? ORDER BY observed_at DESC, id DESC LIMIT ?
    """, (str(event_id), limit)).fetchall()
    return [dict(row) for row in rows]


def list_market_quotes(connection, event_id, market=None, limit=500, *, include_payload=True):
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 5000:
        raise ValueError("limit must be an integer between 1 and 5000")
    columns = "*" if include_payload else (
        "id, event_id, competition_id, sport, market, selection, odds, "
        "provider, bookmaker, point, captured_at"
    )
    if market is None:
        rows = connection.execute(f"""
            SELECT {columns} FROM sport_market_quotes
            WHERE event_id = ? ORDER BY captured_at DESC, id DESC LIMIT ?
        """, (str(event_id), limit)).fetchall()
    else:
        rows = connection.execute(f"""
            SELECT {columns} FROM sport_market_quotes
            WHERE event_id = ? AND market = ?
            ORDER BY captured_at DESC, id DESC LIMIT ?
        """, (str(event_id), str(market).strip().lower(), limit)).fetchall()
    return [dict(row) for row in rows]


def storage_report(connection):
    """Return a read-only summary of persisted provider observations."""
    event_count = connection.execute(
        "SELECT COUNT(*) AS count FROM sport_event_observations"
    ).fetchone()["count"]
    quote_count = connection.execute(
        "SELECT COUNT(*) AS count FROM sport_market_quotes"
    ).fetchone()["count"]
    competition_count = connection.execute(
        """SELECT COUNT(DISTINCT competition_id) AS count
        FROM sport_event_observations"""
    ).fetchone()["count"]
    sport_count = connection.execute(
        "SELECT COUNT(DISTINCT sport) AS count FROM sport_event_observations"
    ).fetchone()["count"]
    latest_event = connection.execute(
        "SELECT MAX(observed_at) AS value FROM sport_event_observations"
    ).fetchone()["value"]
    latest_quote = connection.execute(
        "SELECT MAX(captured_at) AS value FROM sport_market_quotes"
    ).fetchone()["value"]
    return {
        "storage_backend": "postgresql" if getattr(connection, "dialect", "sqlite") == "postgres" else "sqlite",
        "event_observations": event_count,
        "market_quotes": quote_count,
        "competitions_with_events": competition_count,
        "sports_with_events": sport_count,
        "latest_event_observed_at": latest_event,
        "latest_quote_captured_at": latest_quote,
    }


def provider_coverage_report(connection):
    """Report observed provider data per catalogue competition, without model claims."""
    report = []
    for competition_id, competition in sorted(COMPETITIONS.items()):
        event_stats = connection.execute("""
            SELECT COUNT(*) AS event_count,
                   MAX(observed_at) AS latest_event_observed_at
            FROM sport_event_observations
            WHERE competition_id = ?
        """, (competition_id,)).fetchone()
        quote_stats = connection.execute("""
            SELECT COUNT(*) AS quote_count,
                   COUNT(DISTINCT market) AS markets_observed,
                   COUNT(DISTINCT NULLIF(bookmaker, '')) AS bookmakers_observed,
                   MAX(captured_at) AS latest_quote_captured_at
            FROM sport_market_quotes
            WHERE competition_id = ?
        """, (competition_id,)).fetchone()
        providers = connection.execute("""
            SELECT provider FROM sport_event_observations
            WHERE competition_id = ?
            UNION
            SELECT provider FROM sport_market_quotes
            WHERE competition_id = ?
            ORDER BY provider
        """, (competition_id, competition_id)).fetchall()
        event_count = event_stats["event_count"]
        quote_count = quote_stats["quote_count"]
        if quote_count:
            data_status = "ODDS_AVAILABLE"
        elif event_count:
            data_status = "EVENTS_ONLY"
        else:
            data_status = "NOT_CONNECTED"
        report.append({
            "competition_id": competition_id,
            "competition": competition["name"],
            "sport": competition["sport"],
            "provider_data_status": data_status,
            "event_observations": event_count,
            "market_quotes": quote_count,
            "markets_observed": quote_stats["markets_observed"],
            "bookmakers_observed": quote_stats["bookmakers_observed"],
            "providers": [row["provider"] for row in providers],
            "latest_event_observed_at": event_stats["latest_event_observed_at"],
            "latest_quote_captured_at": quote_stats["latest_quote_captured_at"],
            "model_validation": competition["validation"],
            "warning": "Observed data does not establish model validation or live feed health.",
        })
    return report



def record_slip_snapshot(connection, payload, *, commit=True):
    """Persist an immutable proposal snapshot; identical slip sets deduplicate within a Nairobi day."""
    if not isinstance(payload, dict):
        raise ValueError("slip snapshot payload must be an object")
    generated_at = payload.get("generated_at")
    if not isinstance(generated_at, str) or not generated_at.strip():
        raise ValueError("slip snapshot requires generated_at")
    slips = payload.get("slips")
    if not isinstance(slips, list):
        raise ValueError("slip snapshot requires a slips list")
    daily_slate = payload.get("daily_slate")
    generation_day = (
        daily_slate.get("date_eat")
        if isinstance(daily_slate, dict) else None
    )
    if not generation_day:
        try:
            generated_datetime = datetime.fromisoformat(generated_at.replace("Z", "+00:00"))
            if generated_datetime.tzinfo is not None and generated_datetime.utcoffset() is not None:
                generation_day = generated_datetime.astimezone(
                    ZoneInfo("Africa/Nairobi")
                ).date().isoformat()
            else:
                generation_day = generated_at[:10]
        except ValueError:
            generation_day = generated_at[:10]
    identity = json.dumps(
        {
            "generation_day": generation_day,
            "slips": slips,
            "filters": payload.get("filters", {}),
        },
        sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    )
    snapshot_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    cursor = connection.execute("""
        INSERT OR IGNORE INTO multi_sport_slip_snapshots
        (snapshot_id, generated_at, status, slip_count, payload_json)
        VALUES (?, ?, ?, ?, ?)
    """, (
        snapshot_id, generated_at, str(payload.get("status", "unknown")),
        len(slips), encoded,
    ))
    if commit:
        connection.commit()
    return {"snapshot_id": snapshot_id, "inserted": cursor.rowcount == 1}


def list_slip_snapshots(connection, limit=20):
    """Return recent immutable proposal snapshots, newest first."""
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
        raise ValueError("limit must be an integer between 1 and 100")
    rows = connection.execute("""
        SELECT snapshot_id, generated_at, status, slip_count, payload_json
        FROM multi_sport_slip_snapshots
        ORDER BY generated_at DESC, snapshot_id DESC
        LIMIT ?
    """, (limit,)).fetchall()
    return [
        {
            "snapshot_id": row["snapshot_id"],
            "generated_at": row["generated_at"],
            "status": row["status"],
            "slip_count": row["slip_count"],
            "payload": json.loads(row["payload_json"]),
        }
        for row in rows
    ]


def get_slip_snapshot(connection, snapshot_id):
    """Return one stored snapshot, or None when it is not present."""
    row = connection.execute("""
        SELECT snapshot_id, generated_at, status, slip_count, payload_json
        FROM multi_sport_slip_snapshots
        WHERE snapshot_id = ?
    """, (str(snapshot_id),)).fetchone()
    if row is None:
        return None
    return {
        "snapshot_id": row["snapshot_id"],
        "generated_at": row["generated_at"],
        "status": row["status"],
        "slip_count": row["slip_count"],
        "payload": json.loads(row["payload_json"]),
    }


def apply_daily_slip_cap(connection, payload, *, target=10):
    """Keep one disciplined slate of at most target unique slips per Nairobi day.

    Repeated builder runs may discover new combinations. Fixtures can be reused
    across different slips, but identical complete slips are deduplicated and the
    daily proposal cap still applies. This does not count or promise wins.
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("slips"), list):
        raise ValueError("payload must contain a slips list")
    if isinstance(target, bool) or not isinstance(target, int) or target < 1:
        raise ValueError("target must be a positive integer")
    generated_at = payload.get("generated_at")
    if not isinstance(generated_at, str) or len(generated_at) < 10:
        raise ValueError("payload requires an ISO generated_at timestamp")
    try:
        generated_datetime = datetime.fromisoformat(generated_at.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError("payload requires an ISO generated_at timestamp") from error
    if generated_datetime.tzinfo is None or generated_datetime.utcoffset() is None:
        raise ValueError("generated_at must include a timezone offset")
    nairobi = ZoneInfo("Africa/Nairobi")
    day = generated_datetime.astimezone(nairobi).date().isoformat()
    utc_day = generated_datetime.astimezone(timezone.utc).date().isoformat()
    local_start = datetime.combine(
        generated_datetime.astimezone(nairobi).date(), time.min, tzinfo=nairobi
    )
    local_end = local_start + timedelta(days=1)
    utc_start = local_start.astimezone(timezone.utc).isoformat()
    utc_end = local_end.astimezone(timezone.utc).isoformat()

    # Serialize read-filter-write across concurrent builder requests. The caller's
    # subsequent record_slip_snapshot commit releases this transaction/lock.
    if getattr(connection, "dialect", "sqlite") == "postgres":
        connection.execute(
            "LOCK TABLE multi_sport_slip_snapshots IN SHARE ROW EXCLUSIVE MODE"
        )
    elif not getattr(connection, "in_transaction", False):
        connection.execute("BEGIN IMMEDIATE")

    rows = connection.execute(
        """SELECT payload_json FROM multi_sport_slip_snapshots
        WHERE generated_at >= ? AND generated_at < ?
        ORDER BY generated_at, snapshot_id""",
        (utc_start, utc_end),
    ).fetchall()
    # A fixture may legitimately appear in multiple different slips. Only an
    # identical complete slip signature is a duplicate; per-slip distinct-event
    # validation remains the generator/booking workflow's responsibility.
    existing_signatures = set()
    for row in rows:
        try:
            archived = json.loads(row["payload_json"])
        except (TypeError, ValueError, KeyError):
            continue
        for slip in archived.get("slips", []):
            if not isinstance(slip, dict):
                continue
            legs = slip.get("legs", [])
            event_ids = {
                str(leg.get("event_id")) for leg in legs
                if isinstance(leg, dict) and leg.get("event_id") is not None
            }
            if event_ids:
                existing_signatures.add(tuple(sorted(event_ids)))

    previous_signatures = set(existing_signatures)
    accepted = []
    refresh_slips = []
    rejected_duplicate_signatures = 0
    rejected_generation_limit = 0
    rejected_invalid_event_ids = 0
    candidate_slip_count = len(payload["slips"])
    for slip in payload["slips"]:
        if not isinstance(slip, dict):
            rejected_invalid_event_ids += 1
            continue
        event_ids = {
            str(leg.get("event_id")) for leg in slip.get("legs", [])
            if isinstance(leg, dict) and leg.get("event_id") is not None
        }
        if not event_ids:
            rejected_invalid_event_ids += 1
            continue
        signature = tuple(sorted(event_ids))
        if signature in existing_signatures:
            rejected_duplicate_signatures += 1
            if signature in previous_signatures:
                refresh_slips.append(slip)
            continue
        if len(existing_signatures) >= target:
            rejected_generation_limit += 1
            continue
        accepted.append(slip)
        existing_signatures.add(signature)

    payload["slips"] = accepted
    payload["refresh_slips"] = refresh_slips
    payload["eligible_slip_count"] = len(accepted)
    generated_today = len(existing_signatures)
    daily_cap_rejected_count = (
        rejected_duplicate_signatures
        + rejected_generation_limit + rejected_invalid_event_ids
    )
    payload["daily_slate"] = {
        "date_utc": utc_day,
        "date_eat": day,
        "generation_day_timezone": "Africa/Nairobi",
        "candidate_slips_before_daily_cap": candidate_slip_count,
        "accepted_new_slips": len(accepted),
        "daily_cap_rejected_count": daily_cap_rejected_count,
        "daily_cap_rejected_duplicate_signature_count": rejected_duplicate_signatures,
        "refreshable_duplicate_signature_count": len(refresh_slips),
        "daily_cap_rejected_used_fixture_count": 0,
        "daily_cap_rejected_generation_limit_count": rejected_generation_limit,
        "daily_cap_rejected_invalid_event_ids_count": rejected_invalid_event_ids,
        "generated_slips_today": generated_today,
        "daily_generation_cap": target,
        "remaining_generation_slots": max(0, target - generated_today),
        "generation_cap_reached": generated_today >= target,
        "note": "The daily generation cap uses the Africa/Nairobi calendar day. Fixtures may be reused across different slips, while identical complete slip signatures are deduplicated. Only settled results count toward the ten-win performance mission.",
    }
    payload["status"] = (
        "proposed" if accepted
        else "daily_generation_cap_reached" if rejected_generation_limit and generated_today >= target
        else "no_new_daily_slips_due_to_duplicate_signatures"
        if rejected_duplicate_signatures
        else payload.get("status", "no_qualifying_slips")
    )
    return payload
