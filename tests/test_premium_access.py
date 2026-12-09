from datetime import datetime, timedelta, timezone

import pytest

import premium_access as premium
import main
from sports_market_store import connect


@pytest.fixture
def db(tmp_path):
    connection = connect(tmp_path / "premium-test.sqlite3")
    premium.initialize_access_store(connection)
    yield connection
    connection.close()


def make_user(db):
    user = premium.register_user(db, "customer@example.com", "a-very-strong-password")
    return user


def make_pending_payment(db, user_id, amount=499):
    payment_id = premium.create_payment(db, user_id, amount, "254712345678")
    premium._update_payment(
        db, payment_id, status="pending",
        merchant_request_id="merchant-1",
        checkout_request_id="checkout-1",
    )
    return payment_id


def callback(amount=499, result_code=0):
    return {
        "Body": {
            "stkCallback": {
                "MerchantRequestID": "merchant-1",
                "CheckoutRequestID": "checkout-1",
                "ResultCode": result_code,
                "ResultDesc": "Processed",
                "CallbackMetadata": {"Item": [
                    {"Name": "Amount", "Value": amount},
                    {"Name": "MpesaReceiptNumber", "Value": "QWE1234567"},
                ]},
            }
        }
    }


def test_register_and_login_use_hashed_password_and_opaque_session(db):
    user = make_user(db)
    session = premium.create_session(db, user["email"], "a-very-strong-password")
    assert session["token_type"] == "bearer"
    assert premium.user_for_token(db, session["access_token"])["user_id"] == user["user_id"]
    stored = db.execute("SELECT password_hash FROM premium_users").fetchone()["password_hash"]
    assert stored != "a-very-strong-password"
    token_hash = db.execute("SELECT token_hash FROM premium_sessions").fetchone()["token_hash"]
    assert token_hash != session["access_token"]


def test_registration_rejects_duplicate_email_and_weak_password(db):
    make_user(db)
    with pytest.raises(ValueError, match="already exists"):
        premium.register_user(db, "CUSTOMER@example.com", "a-different-strong-password")
    with pytest.raises(ValueError, match="12 and 128"):
        premium.register_user(db, "another@example.com", "short")


def test_invalid_credentials_do_not_create_session(db):
    user = make_user(db)
    with pytest.raises(ValueError, match="incorrect"):
        premium.create_session(db, user["email"], "wrong-password")


@pytest.mark.parametrize(("raw", "expected"), [
    ("0712345678", "254712345678"),
    ("+254712345678", "254712345678"),
    ("0112345678", "254112345678"),
    ("254712345678", "254712345678"),
])
def test_normalizes_kenyan_mpesa_numbers(raw, expected):
    assert premium.normalize_ke_phone(raw) == expected


def test_rejects_non_kenyan_or_invalid_phone():
    with pytest.raises(ValueError):
        premium.normalize_ke_phone("12345")
    with pytest.raises(ValueError):
        premium.normalize_ke_phone("+447700900123")


def test_callback_activates_subscription_only_after_daraja_query_success(db):
    user = make_user(db)
    payment_id = make_pending_payment(db, user["user_id"])
    calls = []

    def verified_query(checkout_id):
        calls.append(checkout_id)
        return {"ResultCode": "0", "ResponseCode": "0", "CheckoutRequestID": checkout_id, "MerchantRequestID": "merchant-1"}

    result = premium.process_stk_callback(db, callback(), status_query=verified_query)
    assert result["status"] == "paid"
    assert calls == ["checkout-1"]
    assert premium.active_subscription(db, user["user_id"])["plan_id"] == "premium_monthly"
    payment = premium.payment_for_user(db, payment_id, user["user_id"])
    assert payment["status"] == "paid"
    assert payment["mpesa_receipt"] == "QWE1234567"


def test_callback_is_idempotent_after_payment_is_confirmed(db):
    user = make_user(db)
    make_pending_payment(db, user["user_id"])
    query_calls = []
    query = lambda checkout: query_calls.append(checkout) or {"ResultCode": "0", "ResponseCode": "0", "CheckoutRequestID": checkout, "MerchantRequestID": "merchant-1"}
    assert premium.process_stk_callback(db, callback(), status_query=query)["status"] == "paid"
    assert premium.process_stk_callback(db, callback(), status_query=query)["status"] == "already_processed"
    count = db.execute("SELECT COUNT(*) AS count FROM premium_subscriptions").fetchone()["count"]
    assert count == 1
    assert len(query_calls) == 1


def test_callback_amount_mismatch_never_activates_access(db):
    user = make_user(db)
    make_pending_payment(db, user["user_id"])
    query_calls = []
    result = premium.process_stk_callback(
        db, callback(amount=1),
        status_query=lambda checkout: query_calls.append(checkout) or {"ResultCode": "0", "ResponseCode": "0", "CheckoutRequestID": checkout, "MerchantRequestID": "merchant-1"},
    )
    assert result["status"] == "review"
    assert query_calls == []
    assert premium.active_subscription(db, user["user_id"]) is None


def test_failed_callback_never_queries_or_activates_access(db):
    user = make_user(db)
    make_pending_payment(db, user["user_id"])
    query_calls = []
    result = premium.process_stk_callback(
        db, callback(result_code=1032),
        status_query=lambda checkout: query_calls.append(checkout) or {},
    )
    assert result["status"] == "failed"
    assert query_calls == []
    assert premium.active_subscription(db, user["user_id"]) is None


def test_unavailable_daraja_query_leaves_payment_pending_verification(db):
    user = make_user(db)
    make_pending_payment(db, user["user_id"])

    def unavailable(_):
        raise RuntimeError("temporary provider outage")

    result = premium.process_stk_callback(db, callback(), status_query=unavailable)
    assert result["status"] == "pending_verification"
    assert premium.active_subscription(db, user["user_id"]) is None


def test_unknown_checkout_callback_is_ignored(db):
    result = premium.process_stk_callback(
        db, {"Body": {"stkCallback": {"CheckoutRequestID": "unknown"}}},
        status_query=lambda _: pytest.fail("must not query unknown checkout"),
    )
    assert result["status"] == "ignored"


def test_premium_api_requires_valid_session_and_active_subscription(monkeypatch, tmp_path):
    db_path = tmp_path / "premium-api.sqlite3"
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(db_path))
    connection = connect(db_path)
    premium.initialize_access_store(connection)
    user = premium.register_user(connection, "premium@example.com", "a-very-strong-password")
    session = premium.create_session(connection, user["email"], "a-very-strong-password")
    connection.close()

    with pytest.raises(Exception) as unauthorized:
        main.premium_automatic_slips(authorization="")
    assert getattr(unauthorized.value, "status_code", None) == 401

    with pytest.raises(Exception) as not_paid:
        main.premium_automatic_slips(authorization="Bearer " + session["access_token"])
    assert getattr(not_paid.value, "status_code", None) == 403



def test_daraja_query_must_match_checkout_and_merchant_ids(db):
    user = make_user(db)
    make_pending_payment(db, user["user_id"])
    result = premium.process_stk_callback(
        db, callback(),
        status_query=lambda checkout: {
            "ResultCode": "0",
            "ResponseCode": "0",
            "CheckoutRequestID": "different-checkout",
            "MerchantRequestID": "merchant-1",
        },
    )
    assert result["status"] == "pending_verification"
    assert premium.active_subscription(db, user["user_id"]) is None


def test_fractional_callback_amount_is_rejected(db):
    user = make_user(db)
    make_pending_payment(db, user["user_id"])
    result = premium.process_stk_callback(
        db, callback(amount=499.5),
        status_query=lambda checkout: pytest.fail("fractional amount must fail before query"),
    )
    assert result["status"] == "review"
    assert premium.active_subscription(db, user["user_id"]) is None


def test_logout_revokes_bearer_session(db):
    user = make_user(db)
    session = premium.create_session(db, user["email"], "a-very-strong-password")
    assert premium.user_for_token(db, session["access_token"]) is not None
    assert premium.revoke_session(db, session["access_token"]) is True
    assert premium.user_for_token(db, session["access_token"]) is None



def test_pending_payment_can_be_reconciled_without_callback(db):
    user = make_user(db)
    payment_id = make_pending_payment(db, user["user_id"])
    result = premium.verify_pending_payment(
        db, payment_id, user["user_id"],
        status_query=lambda checkout: {
            "ResponseCode": "0", "ResultCode": "0",
            "CheckoutRequestID": checkout, "MerchantRequestID": "merchant-1",
        },
    )
    assert result["status"] == "paid"
    assert premium.active_subscription(db, user["user_id"]) is not None


def test_pending_payment_reconciliation_fails_closed_on_wrong_checkout(db):
    user = make_user(db)
    payment_id = make_pending_payment(db, user["user_id"])
    result = premium.verify_pending_payment(
        db, payment_id, user["user_id"],
        status_query=lambda checkout: {
            "ResponseCode": "0", "ResultCode": "0",
            "CheckoutRequestID": "other-checkout", "MerchantRequestID": "merchant-1",
        },
    )
    assert result["status"] == "pending_verification"
    assert premium.active_subscription(db, user["user_id"]) is None



@pytest.mark.parametrize("payload", [None, {}, {"Body": None}, {"Body": {"stkCallback": None}}])
def test_malformed_mpesa_callback_is_ignored(db, payload):
    result = premium.process_stk_callback(db, payload)
    assert result["status"] == "ignored"



def test_stk_push_is_blocked_when_account_already_has_pending_payment(monkeypatch, tmp_path):
    db_path = tmp_path / "pending-guard.sqlite3"
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(db_path))
    connection = connect(db_path)
    premium.initialize_access_store(connection)
    user = premium.register_user(connection, "pending@example.com", "a-very-strong-password")
    session = premium.create_session(connection, user["email"], "a-very-strong-password")
    premium.create_payment(connection, user["user_id"], 499, "254712345678")
    connection.close()

    with pytest.raises(Exception) as blocked:
        main.start_premium_mpesa_payment(
            {"phone_number": "0712345678"},
            authorization="Bearer " + session["access_token"],
        )
    assert getattr(blocked.value, "status_code", None) == 409


def test_pending_payment_lookup_is_scoped_to_user(db):
    first = make_user(db)
    second = premium.register_user(db, "second@example.com", "another-strong-password")
    premium.create_payment(db, first["user_id"], 499, "254712345678")
    assert premium.pending_payment_for_user(db, first["user_id"]) is not None
    assert premium.pending_payment_for_user(db, second["user_id"]) is None


def test_login_rate_limit_activates_after_five_failures_and_clears_on_success(db):
    email = "customer@example.com"
    ip = "203.0.113.10"
    assert not premium.login_is_rate_limited(db, email, ip)
    for _ in range(5):
        premium.record_login_failure(db, email, ip)
    assert premium.login_is_rate_limited(db, email, ip)
    premium.clear_login_failures(db, email)
    assert not premium.login_is_rate_limited(db, email, ip)


def test_login_rate_limit_uses_hashed_email_and_ip_keys(db):
    premium.record_login_failure(db, "customer@example.com", "203.0.113.11")
    row = db.execute("SELECT email_key, ip_key FROM premium_login_attempts").fetchone()
    assert row["email_key"] != "customer@example.com"
    assert row["ip_key"] != "203.0.113.11"
    assert len(row["email_key"]) == 64
    assert len(row["ip_key"]) == 64


def test_renewal_opens_only_in_final_seven_days(db):
    user = make_user(db)
    now = datetime.now(timezone.utc)
    assert premium.renewal_window_open(db, user["user_id"], now=now)
    db.execute("""
        INSERT INTO premium_subscriptions VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, ("sub-future", user["user_id"], "premium_monthly", "active",
          premium._stamp(now - timedelta(days=25)),
          premium._stamp(now + timedelta(days=5)), "payment-future", premium._stamp(now)))
    db.commit()
    assert premium.renewal_window_open(db, user["user_id"], now=now)
    db.execute(
        "UPDATE premium_subscriptions SET ends_at = ? WHERE subscription_id = ?",
        (premium._stamp(now + timedelta(days=20)), "sub-future"),
    )
    db.commit()
    assert not premium.renewal_window_open(db, user["user_id"], now=now)


def test_early_renewal_starts_after_existing_paid_days(db):
    user = make_user(db)
    now = datetime.now(timezone.utc)
    paid_until = now + timedelta(days=4)
    db.execute("""
        INSERT INTO premium_subscriptions VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, ("sub-current", user["user_id"], "premium_monthly", "active",
          premium._stamp(now - timedelta(days=26)),
          premium._stamp(paid_until), "payment-current", premium._stamp(now)))
    db.commit()
    starts = premium.subscription_start_after_payment(db, user["user_id"], now=now)
    assert starts == datetime.fromisoformat(premium._stamp(paid_until))
    assert starts > now


def test_renewal_after_expiry_starts_immediately(db):
    user = make_user(db)
    now = datetime.now(timezone.utc)
    db.execute("""
        INSERT INTO premium_subscriptions VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, ("sub-expired", user["user_id"], "premium_monthly", "active",
          premium._stamp(now - timedelta(days=40)),
          premium._stamp(now - timedelta(days=10)), "payment-expired", premium._stamp(now)))
    db.commit()
    starts = premium.subscription_start_after_payment(db, user["user_id"], now=now)
    assert starts == now


def test_premium_api_requests_full_feed_after_entitlement_check(monkeypatch, tmp_path):
    db_path = tmp_path / "premium-full-api.sqlite3"
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(db_path))
    connection = connect(db_path)
    premium.initialize_access_store(connection)
    user = premium.register_user(connection, "full@example.com", "a-very-strong-password")
    session = premium.create_session(connection, user["email"], "a-very-strong-password")
    now = datetime.now(timezone.utc)
    connection.execute("""
        INSERT INTO premium_subscriptions VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, ("active-sub", user["user_id"], "premium_monthly", "active",
          premium._stamp(now - timedelta(days=1)),
          premium._stamp(now + timedelta(days=29)), "active-payment", premium._stamp(now)))
    connection.commit()
    connection.close()

    captured = {}
    def full_builder(**kwargs):
        captured.update(kwargs)
        return {"preview": kwargs["preview"], "slips": [{"slip_number": 1}]}

    monkeypatch.setattr(main, "build_automatic_multi_sport_slip_proposals", full_builder)
    result = main.premium_automatic_slips(authorization="Bearer " + session["access_token"])
    assert result["preview"] is False
    assert len(result["slips"]) == 1
    assert captured["preview"] is False
