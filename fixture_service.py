
from database import get_connection


def save_fixture(fixture):
    with get_connection() as conn:
        cursor = conn.cursor()

        cursor.execute(
            """
            INSERT OR IGNORE INTO fixtures
            (home_team, away_team, kickoff, competition)
            VALUES (?, ?, ?, ?)
            """,
            (
                fixture["home_team"],
                fixture["away_team"],
                fixture["kickoff"],
                fixture["competition"]
            )
        )

        conn.commit()

        return {
            "saved": cursor.rowcount == 1,
            "fixture_id": cursor.lastrowid if cursor.rowcount == 1 else None
        }


def get_fixtures():
    with get_connection() as conn:
        cursor = conn.cursor()

        cursor.execute("""
            SELECT id, home_team, away_team, kickoff, competition, created_at
            FROM fixtures
            ORDER BY kickoff ASC
        """)

        return [dict(row) for row in cursor.fetchall()]
      
