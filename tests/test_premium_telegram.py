from datetime import datetime, timedelta, timezone

import pytest

import premium_telegram as telegram


@pytest.fixture
def db(tmp_path):
    import sqlite3
    connection = sqlite3.connect(tmp_path / "telegram.sqlite3")
    connection.row_factory = sqlite3.Row
    connection.execute("""
        CREATE TABLE premium_users (
            user_id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL, created_at TEXT NOT NULL
        )
    """)
    connection.execute("""
        CREATE TABLE premium_subscriptions (
            subscription_id TEXT PRIMARY KEY, user_id TEXT NOT NULL,
            plan_id TEXT NOT NULL, status TEXT NOT NULL, starts_at TEXT NOT NULL,
            ends_at TEXT NOT NULL, payment_id TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL
        )
    """)
    telegram.initialize_telegram_store(connection)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    connection.execute(
        "INSERT INTO premium_users VALUES (?, ?, ?, ?)",
        ("user-1", "one@example.com", "hash", now),
    )
    connection.execute(
        "INSERT INTO premium_users VALUES (?, ?, ?, ?)",
        ("user-2", "two@example.com", "hash", now),
    )
    connection.commit()
    yield connection
    connection.close()


def test_link_token_is_one_time_and_links_chat(db):
    link = telegram.create_link_token(db, "user-1")
    assert telegram.link_chat_with_token(db, link["token"], 123456)
    assert telegram.link_status(db, "user-1")["linked"] is True
    assert not telegram.link_chat_with_token(db, link["token"], 987654)


def test_expired_link_token_is_rejected(db):
    link = telegram.create_link_token(db, "user-1")
    expired = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    db.execute(
        "UPDATE premium_telegram_links SET link_expires_at = ? WHERE user_id = ?",
        (expired, "user-1"),
    )
    db.commit()
    assert not telegram.link_chat_with_token(db, link["token"], 123456)
    assert telegram.link_status(db, "user-1")["linked"] is False


def test_telegram_start_and_stop_commands(db):
    link = telegram.create_link_token(db, "user-1")
    started = telegram.process_telegram_update(db, {
        "message": {"chat": {"id": 555}, "text": "/start " + link["token"]}
    })
    assert started["status"] == "linked"
    stopped = telegram.process_telegram_update(db, {
        "message": {"chat": {"id": 555}, "text": "/stop"}
    })
    assert stopped["status"] == "opted_out"
    assert telegram.link_status(db, "user-1")["linked"] is False


def test_unpaid_or_expired_users_are_not_telegram_recipients(db):
    link = telegram.create_link_token(db, "user-1")
    telegram.link_chat_with_token(db, link["token"], 111)
    now = datetime.now(timezone.utc)
    db.execute("""
        INSERT INTO premium_subscriptions VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, ("sub-1", "user-1", "premium_monthly", "active",
          (now - timedelta(days=31)).isoformat(),
          (now - timedelta(days=1)).isoformat(), "payment-1", now.isoformat()))
    db.commit()
    result = telegram.deliver_to_active_subscribers(
        db, "A Premium update", "snapshot-1",
        sender=lambda *_: pytest.fail("expired account must not receive messages"),
    )
    assert result == {"eligible": 0, "sent": 0, "failed": 0, "duplicate": 0}


def test_delivery_is_deduplicated_and_only_active_opted_in_users_receive(db):
    link = telegram.create_link_token(db, "user-1")
    telegram.link_chat_with_token(db, link["token"], 111)
    now = datetime.now(timezone.utc)
    db.execute("""
        INSERT INTO premium_subscriptions VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, ("sub-1", "user-1", "premium_monthly", "active",
          (now - timedelta(days=1)).isoformat(),
          (now + timedelta(days=29)).isoformat(), "payment-1", now.isoformat()))
    db.commit()
    sent = []
    sender = lambda chat_id, message: sent.append((chat_id, message))
    first = telegram.deliver_to_active_subscribers(db, "New report", "report-2026-01", sender=sender)
    second = telegram.deliver_to_active_subscribers(db, "New report", "report-2026-01", sender=sender)
    assert first["sent"] == 1
    assert second["duplicate"] == 1
    assert sent == [("111", "New report")]


def test_failed_delivery_is_recorded_without_leaking_provider_error(db):
    link = telegram.create_link_token(db, "user-1")
    telegram.link_chat_with_token(db, link["token"], 111)
    now = datetime.now(timezone.utc)
    db.execute("""
        INSERT INTO premium_subscriptions VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, ("sub-1", "user-1", "premium_monthly", "active",
          (now - timedelta(days=1)).isoformat(),
          (now + timedelta(days=29)).isoformat(), "payment-1", now.isoformat()))
    db.commit()

    def fail(*_):
        raise RuntimeError("sensitive provider response must not be stored")

    result = telegram.deliver_to_active_subscribers(db, "New report", "report-fail", sender=fail)
    row = db.execute("SELECT status, error_code FROM premium_telegram_deliveries").fetchone()
    assert result["failed"] == 1
    assert row["status"] == "failed"
    assert row["error_code"] == "RuntimeError"


def test_unlink_removes_recipient_and_opt_out(db):
    link = telegram.create_link_token(db, "user-1")
    telegram.link_chat_with_token(db, link["token"], 111)
    assert telegram.unlink_chat(db, "user-1")
    assert telegram.link_status(db, "user-1")["linked"] is False


def test_delivery_message_limits_are_enforced(db):
    with pytest.raises(ValueError):
        telegram.deliver_to_active_subscribers(db, "", "key")
    with pytest.raises(ValueError):
        telegram.deliver_to_active_subscribers(db, "x" * 4000, "key")


def test_failed_delivery_can_be_retried_with_same_key(db):
    link = telegram.create_link_token(db, "user-1")
    telegram.link_chat_with_token(db, link["token"], 111)
    now = datetime.now(timezone.utc)
    db.execute("""
        INSERT INTO premium_subscriptions VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, ("sub-1", "user-1", "premium_monthly", "active",
          (now - timedelta(days=1)).isoformat(),
          (now + timedelta(days=29)).isoformat(), "payment-1", now.isoformat()))
    db.commit()
    first = telegram.deliver_to_active_subscribers(
        db, "Retry me", "retry-key", sender=lambda *_: (_ for _ in ()).throw(RuntimeError("temporary"))
    )
    sent = []
    second = telegram.deliver_to_active_subscribers(
        db, "Retry me", "retry-key", sender=lambda chat, message: sent.append((chat, message))
    )
    assert first["failed"] == 1
    assert second["sent"] == 1
    assert sent == [("111", "Retry me")]


def test_premium_message_formats_original_proposal_summary_without_raw_feed():
    message = telegram.build_premium_slip_message({
        "generated_at": "2026-12-09T12:00:00+00:00",
        "candidate_count": 8,
        "slips": [{
            "slip_number": 1,
            "leg_count": 2,
            "combined_odds": 2.75,
            "estimated_probability": 0.52,
            "legs": [{
                "sport_name": "Football",
                "participant_a": "Team A",
                "participant_b": "Team B",
                "selection": "Team A",
                "market": "1x2",
                "odds": 1.45,
                "bookmaker_count": 4,
            }],
        }],
    })
    assert "SPORTS MACHINE PREMIUM" in message
    assert "Team A vs Team B" in message
    assert "2.75" in message
    assert "Human review required" in message
    assert "No bets are placed" in message


def test_premium_message_is_not_sent_when_no_qualifying_slips():
    assert telegram.build_premium_slip_message({"slips": []}) is None



def test_internal_publisher_passes_ingest_token_to_direct_route_helper(monkeypatch):
    import main

    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "internal-ingest-secret")
    monkeypatch.setattr(telegram, "verify_delivery_token", lambda token: token == "delivery-secret")
    captured = {}

    def build(**kwargs):
        captured.update(kwargs)
        return {"slips": [], "generated_at": "2026-12-10T00:00:00+00:00"}

    monkeypatch.setattr(main, "build_automatic_multi_sport_slip_proposals", build)
    result = main.publish_latest_premium_telegram_update(
        authorization="Bearer delivery-secret"
    )

    assert result["status"] == "no_qualifying_slips"
    assert captured["preview"] is False
    assert captured["authorization"] == "Bearer internal-ingest-secret"
