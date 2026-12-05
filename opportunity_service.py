
import json

from database import get_connection
from scoring import score_opportunity


def add_opportunity(opportunity):
    score_result = score_opportunity(opportunity)

    numeric_score = score_result["score"]

    values = [
        opportunity["title"],
        opportunity["description"],
        opportunity["category"],
        opportunity["url"],
        opportunity["source"],
        numeric_score,
    ]

    values = [
        json.dumps(value) if isinstance(value, (dict, list)) else value
        for value in values
    ]

    with get_connection() as conn:
        cursor = conn.cursor()

        cursor.execute(
            """
            INSERT INTO opportunities
            (title, description, category, url, source, score)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            values,
        )

        conn.commit()

    return score_result


def get_opportunities():
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM opportunities")
        return cursor.fetchall()
        
