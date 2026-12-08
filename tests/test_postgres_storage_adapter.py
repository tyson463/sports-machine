def test_postgres_connection_translates_placeholders_and_idempotent_inserts():
    from sports_market_store import PostgresConnection

    class Cursor:
        rowcount = 1

    class FakeRawConnection:
        def __init__(self):
            self.calls = []

        def execute(self, sql, params):
            self.calls.append((sql, params))
            return Cursor()

    raw = FakeRawConnection()
    connection = PostgresConnection(raw)
    connection.execute(
        "INSERT OR IGNORE INTO observations (a, b, c) VALUES (?, ?, ?)",
        ("one", "two", "three"),
    )
    sql, params = raw.calls[0]
    assert sql == (
        "INSERT INTO observations (a, b, c) VALUES (%s, %s, %s) "
        "ON CONFLICT DO NOTHING"
    )
    assert params == ("one", "two", "three")


def test_postgres_connection_translates_regular_queries():
    from sports_market_store import PostgresConnection

    class FakeRawConnection:
        def __init__(self):
            self.calls = []

        def execute(self, sql, params):
            self.calls.append((sql, params))
            return object()

    raw = FakeRawConnection()
    PostgresConnection(raw).execute(
        "SELECT * FROM observations WHERE event_id = ? AND provider = ?",
        ("event-1", "feed"),
    )
    assert raw.calls == [(
        "SELECT * FROM observations WHERE event_id = %s AND provider = %s",
        ("event-1", "feed"),
    )]
