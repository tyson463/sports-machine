"""Premium accounts, server-side entitlements, and verified M-Pesa STK payments.

Payment callbacks are treated as notifications only. A subscription is activated
only after the matching Daraja STK status query confirms success and the amount
matches the server-created payment record.
"""
from datetime import datetime, timedelta, timezone
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import uuid
from zoneinfo import ZoneInfo

import httpx


def _now():
    return datetime.now(timezone.utc)


def _stamp(value=None):
    return (value or _now()).astimezone(timezone.utc).isoformat(timespec="seconds")


def initialize_access_store(connection):
    postgres = getattr(connection, "dialect", "sqlite") == "postgres"
    connection.execute("""
        CREATE TABLE IF NOT EXISTS premium_users (
            user_id TEXT PRIMARY KEY,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS premium_sessions (
            token_hash TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_premium_sessions_user
        ON premium_sessions(user_id, expires_at)
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS premium_login_attempts (
            attempt_id TEXT PRIMARY KEY,
            email_key TEXT NOT NULL,
            ip_key TEXT NOT NULL,
            attempted_at TEXT NOT NULL
        )
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_premium_login_attempts_email
        ON premium_login_attempts(email_key, attempted_at)
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_premium_login_attempts_ip
        ON premium_login_attempts(ip_key, attempted_at)
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS premium_payments (
            payment_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            amount_kes INTEGER NOT NULL,
            status TEXT NOT NULL,
            phone_number TEXT NOT NULL,
            merchant_request_id TEXT,
            checkout_request_id TEXT UNIQUE,
            mpesa_receipt TEXT,
            result_code TEXT,
            result_description TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_premium_payments_user
        ON premium_payments(user_id, created_at)
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS premium_subscriptions (
            subscription_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            plan_id TEXT NOT NULL,
            status TEXT NOT NULL,
            starts_at TEXT NOT NULL,
            ends_at TEXT NOT NULL,
            payment_id TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL
        )
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_premium_subscriptions_user
        ON premium_subscriptions(user_id, status, ends_at)
    """)
    connection.commit()


def _password_record(password):
    if not isinstance(password, str) or not 12 <= len(password) <= 128:
        raise ValueError("password must contain between 12 and 128 characters")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return "scrypt$16384$8$1$" + salt.hex() + "$" + digest.hex()


def _verify_password(password, record):
    try:
        scheme, n, r, p, salt_hex, digest_hex = record.split("$")
        if scheme != "scrypt":
            return False
        candidate = hashlib.scrypt(
            password.encode("utf-8"), salt=bytes.fromhex(salt_hex),
            n=int(n), r=int(r), p=int(p), dklen=len(bytes.fromhex(digest_hex)),
        )
        return hmac.compare_digest(candidate.hex(), digest_hex)
    except (AttributeError, TypeError, ValueError):
        return False


def register_user(connection, email, password):
    if not isinstance(email, str):
        raise ValueError("a valid email address is required")
    normalized = email.strip().lower()
    if len(normalized) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", normalized):
        raise ValueError("a valid email address is required")
    password_hash = _password_record(password)
    user_id = str(uuid.uuid4())
    try:
        connection.execute(
            "INSERT INTO premium_users (user_id, email, password_hash, created_at) VALUES (?, ?, ?, ?)",
            (user_id, normalized, password_hash, _stamp()),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        existing = connection.execute(
            "SELECT user_id FROM premium_users WHERE email = ?", (normalized,)
        ).fetchone()
        if existing:
            raise ValueError("an account with this email already exists")
        raise
    return {"user_id": user_id, "email": normalized}



def _login_key(value):
    pepper = os.getenv("LOGIN_RATE_LIMIT_PEPPER") or os.getenv("SPORTS_MACHINE_INGEST_TOKEN") or "sports-machine-login-rate-limit-v1"
    raw = str(value or "").strip().lower()
    return hmac.new(pepper.encode(), raw.encode(), hashlib.sha256).hexdigest()


def login_is_rate_limited(connection, email, ip_address, *, now=None):
    cutoff = _stamp((now or _now()) - timedelta(minutes=15))
    email_count = connection.execute(
        "SELECT COUNT(*) AS count FROM premium_login_attempts WHERE email_key = ? AND attempted_at > ?",
        (_login_key(email), cutoff),
    ).fetchone()["count"]
    ip_count = connection.execute(
        "SELECT COUNT(*) AS count FROM premium_login_attempts WHERE ip_key = ? AND attempted_at > ?",
        (_login_key(ip_address), cutoff),
    ).fetchone()["count"]
    return email_count >= 5 or ip_count >= 20


def record_login_failure(connection, email, ip_address):
    now = _stamp()
    connection.execute("""
        INSERT INTO premium_login_attempts (attempt_id, email_key, ip_key, attempted_at)
        VALUES (?, ?, ?, ?)
    """, (str(uuid.uuid4()), _login_key(email), _login_key(ip_address), now))
    cutoff = _stamp(_now() - timedelta(days=1))
    connection.execute("DELETE FROM premium_login_attempts WHERE attempted_at <= ?", (cutoff,))
    connection.commit()


def clear_login_failures(connection, email):
    connection.execute("DELETE FROM premium_login_attempts WHERE email_key = ?", (_login_key(email),))
    connection.commit()


def create_session(connection, email, password, *, lifetime_days=7):
    row = connection.execute(
        "SELECT user_id, email, password_hash FROM premium_users WHERE email = ?",
        (str(email).strip().lower(),),
    ).fetchone()
    if row is None or not _verify_password(password, row["password_hash"]):
        raise ValueError("email or password is incorrect")
    token = secrets.token_urlsafe(36)
    expires = _stamp(_now() + timedelta(days=lifetime_days))
    connection.execute(
        "INSERT INTO premium_sessions (token_hash, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
        (hashlib.sha256(token.encode()).hexdigest(), row["user_id"], expires, _stamp()),
    )
    connection.commit()
    return {"access_token": token, "token_type": "bearer", "expires_at": expires,
            "user": {"user_id": row["user_id"], "email": row["email"]}}


def user_for_token(connection, token):
    if not isinstance(token, str) or not token:
        return None
    digest = hashlib.sha256(token.encode()).hexdigest()
    row = connection.execute("""
        SELECT u.user_id, u.email, s.expires_at
        FROM premium_sessions s JOIN premium_users u ON u.user_id = s.user_id
        WHERE s.token_hash = ?
    """, (digest,)).fetchone()
    if row is None:
        return None
    try:
        if datetime.fromisoformat(row["expires_at"]) <= _now():
            connection.execute("DELETE FROM premium_sessions WHERE token_hash = ?", (digest,))
            connection.commit()
            return None
    except (TypeError, ValueError):
        return None
    return {"user_id": row["user_id"], "email": row["email"]}


def revoke_session(connection, token):
    if not isinstance(token, str) or not token:
        return False
    digest = hashlib.sha256(token.encode()).hexdigest()
    cursor = connection.execute("DELETE FROM premium_sessions WHERE token_hash = ?", (digest,))
    connection.commit()
    return cursor.rowcount == 1


def active_subscription(connection, user_id):
    row = connection.execute("""
        SELECT subscription_id, plan_id, status, starts_at, ends_at
        FROM premium_subscriptions
        WHERE user_id = ? AND status = 'active' AND starts_at <= ? AND ends_at > ?
        ORDER BY ends_at DESC LIMIT 1
    """, (user_id, _stamp(), _stamp())).fetchone()
    return dict(row) if row else None


def renewal_window_open(connection, user_id, *, now=None):
    """Allow manual renewal during the final seven days of the latest paid term."""
    row = connection.execute("""
        SELECT ends_at FROM premium_subscriptions
        WHERE user_id = ? AND status = 'active'
        ORDER BY ends_at DESC LIMIT 1
    """, (user_id,)).fetchone()
    if row is None:
        return True
    try:
        ends_at = datetime.fromisoformat(row["ends_at"])
    except (TypeError, ValueError):
        return False
    current = now or _now()
    return ends_at <= current + timedelta(days=7)


def subscription_start_after_payment(connection, user_id, *, now=None):
    """Start renewal after any currently paid future term, never overlap days."""
    current = now or _now()
    row = connection.execute("""
        SELECT ends_at FROM premium_subscriptions
        WHERE user_id = ? AND status = 'active'
        ORDER BY ends_at DESC LIMIT 1
    """, (user_id,)).fetchone()
    if row is None:
        return current
    try:
        existing_end = datetime.fromisoformat(row["ends_at"])
    except (TypeError, ValueError):
        return current
    return max(current, existing_end)


def create_payment(connection, user_id, amount_kes, phone_number):
    payment_id = str(uuid.uuid4())
    now = _stamp()
    connection.execute("""
        INSERT INTO premium_payments
        (payment_id, user_id, amount_kes, status, phone_number, created_at, updated_at)
        VALUES (?, ?, ?, 'initiating', ?, ?, ?)
    """, (payment_id, user_id, amount_kes, phone_number, now, now))
    connection.commit()
    return payment_id


def payment_for_user(connection, payment_id, user_id):
    row = connection.execute(
        "SELECT payment_id, amount_kes, status, phone_number, checkout_request_id, mpesa_receipt, created_at, updated_at FROM premium_payments WHERE payment_id = ? AND user_id = ?",
        (payment_id, user_id),
    ).fetchone()
    return dict(row) if row else None


def pending_payment_for_user(connection, user_id):
    row = connection.execute("""
        SELECT payment_id, amount_kes, status, phone_number, created_at
        FROM premium_payments
        WHERE user_id = ? AND status IN ('initiating', 'pending', 'pending_verification')
        ORDER BY created_at DESC LIMIT 1
    """, (user_id,)).fetchone()
    return dict(row) if row else None


def _update_payment(connection, payment_id, *, status=None, merchant_request_id=None,
                    checkout_request_id=None, mpesa_receipt=None, result_code=None,
                    result_description=None):
    fields = ["updated_at = ?"]
    values = [_stamp()]
    for column, value in (
        ("status", status), ("merchant_request_id", merchant_request_id),
        ("checkout_request_id", checkout_request_id), ("mpesa_receipt", mpesa_receipt),
        ("result_code", result_code), ("result_description", result_description),
    ):
        if value is not None:
            fields.append(column + " = ?")
            values.append(str(value)[:500])
    values.append(payment_id)
    connection.execute(
        "UPDATE premium_payments SET " + ", ".join(fields) + " WHERE payment_id = ?",
        tuple(values),
    )
    connection.commit()


def normalize_ke_phone(value):
    if not isinstance(value, str):
        raise ValueError("enter a Kenyan M-Pesa phone number")
    digits = re.sub(r"\D", "", value)
    if digits.startswith("0") and len(digits) == 10:
        digits = "254" + digits[1:]
    elif digits.startswith("7") and len(digits) == 9:
        digits = "254" + digits
    elif digits.startswith("1") and len(digits) == 9:
        digits = "254" + digits
    if not re.fullmatch(r"254[17]\d{8}", digits):
        raise ValueError("enter a valid Kenyan M-Pesa number, e.g. 0712345678")
    return digits


def _daraja_config():
    consumer_key = os.getenv("DARAJA_CONSUMER_KEY", "").strip()
    consumer_secret = os.getenv("DARAJA_CONSUMER_SECRET", "").strip()
    shortcode = os.getenv("DARAJA_SHORTCODE", "").strip()
    passkey = os.getenv("DARAJA_PASSKEY", "").strip()
    callback_url = os.getenv("DARAJA_CALLBACK_URL", "").strip()
    environment = os.getenv("DARAJA_ENV", "sandbox").strip().lower()
    if not all((consumer_key, consumer_secret, shortcode, passkey, callback_url)):
        raise RuntimeError("M-Pesa Daraja is not configured on this deployment.")
    if environment not in {"sandbox", "production"}:
        raise RuntimeError("DARAJA_ENV must be sandbox or production.")
    if not callback_url.startswith("https://"):
        raise RuntimeError("DARAJA_CALLBACK_URL must be a public HTTPS URL.")
    base_url = "https://sandbox.safaricom.co.ke" if environment == "sandbox" else "https://api.safaricom.co.ke"
    return consumer_key, consumer_secret, shortcode, passkey, callback_url, base_url


def _daraja_access_token(client, key, secret, base_url):
    response = client.get(
        base_url + "/oauth/v1/generate?grant_type=client_credentials",
        auth=(key, secret), timeout=20,
    )
    response.raise_for_status()
    payload = response.json()
    token = payload.get("access_token")
    if not isinstance(token, str) or not token:
        raise RuntimeError("Daraja did not return an access token.")
    return token


def initiate_stk_push(phone_number, amount_kes, payment_id):
    key, secret, shortcode, passkey, callback_url, base_url = _daraja_config()
    local_stamp = datetime.now(ZoneInfo("Africa/Nairobi")).strftime("%Y%m%d%H%M%S")
    password = base64.b64encode((shortcode + passkey + local_stamp).encode()).decode()
    with httpx.Client() as client:
        token = _daraja_access_token(client, key, secret, base_url)
        response = client.post(
            base_url + "/mpesa/stkpush/v1/processrequest",
            headers={"Authorization": "Bearer " + token},
            json={
                "BusinessShortCode": shortcode,
                "Password": password,
                "Timestamp": local_stamp,
                "TransactionType": "CustomerPayBillOnline",
                "Amount": int(amount_kes),
                "PartyA": phone_number,
                "PartyB": shortcode,
                "PhoneNumber": phone_number,
                "CallBackURL": callback_url,
                "AccountReference": "SPORTSMACH",
                "TransactionDesc": "SM Premium",
            },
            timeout=25,
        )
        response.raise_for_status()
        payload = response.json()
    if str(payload.get("ResponseCode")) != "0" or not payload.get("CheckoutRequestID"):
        raise RuntimeError("Daraja did not accept the STK Push request.")
    return {
        "merchant_request_id": payload.get("MerchantRequestID"),
        "checkout_request_id": payload["CheckoutRequestID"],
        "customer_message": payload.get("CustomerMessage", "STK Push request accepted."),
    }


def query_stk_status(checkout_request_id):
    key, secret, shortcode, passkey, _, base_url = _daraja_config()
    local_stamp = datetime.now(ZoneInfo("Africa/Nairobi")).strftime("%Y%m%d%H%M%S")
    password = base64.b64encode((shortcode + passkey + local_stamp).encode()).decode()
    with httpx.Client() as client:
        token = _daraja_access_token(client, key, secret, base_url)
        response = client.post(
            base_url + "/mpesa/stkpushquery/v1/query",
            headers={"Authorization": "Bearer " + token},
            json={
                "BusinessShortCode": shortcode,
                "Password": password,
                "Timestamp": local_stamp,
                "CheckoutRequestID": checkout_request_id,
            },
            timeout=25,
        )
        response.raise_for_status()
        return response.json()


def _callback_metadata(callback):
    metadata = callback.get("CallbackMetadata")
    if not isinstance(metadata, dict):
        return {}
    items = metadata.get("Item", [])
    if not isinstance(items, list):
        return {}
    return {
        item.get("Name"): item.get("Value")
        for item in items if isinstance(item, dict) and isinstance(item.get("Name"), str)
    }


def process_stk_callback(connection, payload, *, status_query=query_stk_status):
    """Handle a callback; query Daraja before changing payment or entitlement state."""
    body = payload.get("Body") if isinstance(payload, dict) else None
    callback = body.get("stkCallback") if isinstance(body, dict) else None
    if not isinstance(callback, dict):
        return {"status": "ignored", "reason": "invalid_callback_shape"}
    checkout_id = callback.get("CheckoutRequestID")
    if not isinstance(checkout_id, str) or not checkout_id:
        return {"status": "ignored", "reason": "missing_checkout_request_id"}
    row = connection.execute(
        "SELECT payment_id, user_id, amount_kes, status, merchant_request_id FROM premium_payments WHERE checkout_request_id = ?",
        (checkout_id,),
    ).fetchone()
    if row is None:
        return {"status": "ignored", "reason": "unknown_checkout_request"}
    if row["status"] == "paid":
        return {"status": "already_processed", "payment_id": row["payment_id"]}
    if str(callback.get("ResultCode")) != "0":
        _update_payment(
            connection, row["payment_id"], status="failed",
            result_code=callback.get("ResultCode"),
            result_description=callback.get("ResultDesc", "Payment was not completed."),
        )
        return {"status": "failed", "payment_id": row["payment_id"]}
    metadata = _callback_metadata(callback)
    try:
        amount_value = float(metadata.get("Amount"))
        callback_amount = int(amount_value) if amount_value.is_integer() else None
    except (TypeError, ValueError):
        callback_amount = None
    receipt = metadata.get("MpesaReceiptNumber")
    if callback_amount != int(row["amount_kes"]) or not isinstance(receipt, str) or not receipt.strip():
        _update_payment(
            connection, row["payment_id"], status="review",
            result_code="callback_metadata_mismatch",
            result_description="Payment callback amount or receipt metadata did not match the expected format.",
        )
        return {"status": "review", "payment_id": row["payment_id"]}
    try:
        query_result = status_query(checkout_id)
    except Exception:
        _update_payment(
            connection, row["payment_id"], status="pending_verification",
            result_code="daraja_query_unavailable",
            result_description="Payment callback received; waiting for Daraja status verification.",
        )
        return {"status": "pending_verification", "payment_id": row["payment_id"]}
    if not isinstance(query_result, dict):
        _update_payment(
            connection, row["payment_id"], status="pending_verification",
            result_code="invalid_daraja_response",
            result_description="Daraja returned an invalid status response.",
        )
        return {"status": "pending_verification", "payment_id": row["payment_id"]}
    query_checkout_id = query_result.get("CheckoutRequestID")
    query_merchant_id = query_result.get("MerchantRequestID")
    identity_matches = (
        query_checkout_id == checkout_id
        and (not row["merchant_request_id"] or query_merchant_id == row["merchant_request_id"])
    )
    if (
        str(query_result.get("ResultCode")) != "0"
        or str(query_result.get("ResponseCode")) != "0"
        or not identity_matches
    ):
        _update_payment(
            connection, row["payment_id"], status="pending_verification",
            result_code=query_result.get("ResultCode", "not_confirmed"),
            result_description="Daraja status query has not confirmed successful payment.",
        )
        return {"status": "pending_verification", "payment_id": row["payment_id"]}
    now = _now()
    start_time = subscription_start_after_payment(connection, row["user_id"], now=now)
    start = _stamp(start_time)
    end = _stamp(start_time + timedelta(days=30))
    connection.execute("""
        INSERT OR IGNORE INTO premium_subscriptions
        (subscription_id, user_id, plan_id, status, starts_at, ends_at, payment_id, created_at)
        VALUES (?, ?, 'premium_monthly', 'active', ?, ?, ?, ?)
    """, (str(uuid.uuid4()), row["user_id"], start, end, row["payment_id"], _stamp(now)))
    _update_payment(
        connection, row["payment_id"], status="paid", mpesa_receipt=receipt.strip(),
        result_code="0", result_description="Daraja status query confirmed payment.",
    )
    return {"status": "paid", "payment_id": row["payment_id"], "subscription_days": 30}


def daraja_is_configured():
    try:
        _daraja_config()
        return True
    except RuntimeError:
        return False


def verify_pending_payment(connection, payment_id, user_id, *, status_query=query_stk_status):
    """Reconcile a pending checkout directly with Daraja after a missed callback."""
    row = connection.execute("""
        SELECT payment_id, user_id, status, checkout_request_id, merchant_request_id
        FROM premium_payments WHERE payment_id = ? AND user_id = ?
    """, (payment_id, user_id)).fetchone()
    if row is None:
        return None
    if row["status"] == "paid":
        return {"status": "paid", "payment_id": payment_id}
    if row["status"] not in {"pending", "pending_verification"} or not row["checkout_request_id"]:
        return {"status": row["status"], "payment_id": payment_id}
    try:
        result = status_query(row["checkout_request_id"])
    except Exception:
        return {"status": "pending_verification", "payment_id": payment_id}
    identifiers_match = (
        result.get("CheckoutRequestID") == row["checkout_request_id"]
        and (not row["merchant_request_id"] or result.get("MerchantRequestID") == row["merchant_request_id"])
    )
    if (
        str(result.get("ResponseCode")) != "0"
        or str(result.get("ResultCode")) != "0"
        or not identifiers_match
    ):
        return {"status": "pending_verification", "payment_id": payment_id}
    now = _now()
    start_time = subscription_start_after_payment(connection, user_id, now=now)
    start = _stamp(start_time)
    end = _stamp(start_time + timedelta(days=30))
    connection.execute("""
        INSERT OR IGNORE INTO premium_subscriptions
        (subscription_id, user_id, plan_id, status, starts_at, ends_at, payment_id, created_at)
        VALUES (?, ?, 'premium_monthly', 'active', ?, ?, ?, ?)
    """, (str(uuid.uuid4()), user_id, start, end, payment_id, _stamp(now)))
    _update_payment(
        connection, payment_id, status="paid", result_code="0",
        result_description="Daraja status query confirmed payment.",
    )
    return {"status": "paid", "payment_id": payment_id, "subscription_days": 30}


def premium_monthly_price():
    raw = os.getenv("PREMIUM_MONTHLY_PRICE_KES", "").strip()
    if not raw:
        raise RuntimeError("Premium pricing has not been configured.")
    try:
        amount = int(raw)
    except ValueError as error:
        raise RuntimeError("Premium pricing configuration must be a whole KES amount.") from error
    if amount < 1 or amount > 100000:
        raise RuntimeError("Premium monthly price must be between KES 1 and KES 100,000.")
    return amount
