from database import get_connection
from scoring import score_opportunity


def add_opportunity(opportunity):
    score = score_opportunity(opportunity)

    with get_connection() as conn:
        cursor = conn.cursor()

        cursor.execute(
            """
            INSERT INTO opportunities
            (title, description, category, url, source, score)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                opportunity["title"],
                opportunity["description"],
                opportunity["category"],
                opportunity["url"],
                opportunity["source"],
                score,
            ),
        )

        conn.commit()

    return score


def get_opportunities():
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM opportunities")
        return cursor.fetchall()
