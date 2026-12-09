"""Opt-in, subscription-gated Telegram delivery for Sports Machine Premium.

Telegram chat IDs are stored only after a customer starts the bot with a short-lived
one-time linking token. Every delivery rechecks the current entitlement and uses a
unique delivery key to prevent duplicate sends on retries.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import os
import secrets

import httpx


def _now():
    return datetime.now(timezone.utc)


def _stamp(value=None):
    return (value or _now()).astimezone(timezone.utc).isoformat(timespec="seconds")


def initialize_telegram_store(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS premium_telegram_links (
            user_id TEXT PRIMARY KEY,
            chat_id TEXT UNIQUE,
            link_token_hash TEXT UNIQUE,
            link_expires_at TEXT,
            linked_at TEXT,
            opted_in INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS premium_telegram_deliveries (
            delivery_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            delivery_key TEXT NOT NULL,
            status TEXT NOT NULL,
            error_code TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(user_id, delivery_key)
        )
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_premium_telegram_delivery_status
        ON premium_telegram_deliveries(status, updated_at)
    """)
    connection.commit()


def create_link_token(connection, user_id, *, lifetime_minutes=15):
    token = secrets.token_urlsafe(32)
    now = _now()
    digest = hashlib.sha256(token.encode()).hexdigest()
    connection.execute("""
        INSERT INTO premium_telegram_links
            (user_id, chat_id, link_token_hash, link_expires_at, linked_at, opted_in, updated_at)
        VALUES (?, NULL, ?, ?, NULL, 0, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            chat_id = NULL, link_token_hash = excluded.link_token_hash,
            link_expires_at = excluded.link_expires_at, linked_at = NULL,
            opted_in = 0, updated_at = excluded.updated_at
    """, (user_id, digest, _stamp(now + timedelta(minutes=lifetime_minutes)), _stamp(now)))
    connection.commit()
    return {"token": token, "expires_at": _stamp(now + timedelta(minutes=lifetime_minutes))}


def link_chat_with_token(connection, token, chat_id):
    if not isinstance(token, str) or not token or not isinstance(chat_id, (str, int)):
        return False
    digest = hashlib.sha256(token.encode()).hexdigest()
    row = connection.execute("""
        SELECT user_id, link_expires_at FROM premium_telegram_links
        WHERE link_token_hash = ?
    """, (digest,)).fetchone()
    if row is None:
        return False
    try:
        if datetime.fromisoformat(row["link_expires_at"]) <= _now():
            return False
    except (TypeError, ValueError):
        return False
    now = _stamp()
    try:
        connection.execute("""
            UPDATE premium_telegram_links
            SET chat_id = ?, link_token_hash = NULL, link_expires_at = NULL,
                linked_at = ?, opted_in = 1, updated_at = ?
            WHERE user_id = ?
        """, (str(chat_id), now, now, row["user_id"]))
        connection.commit()
    except Exception:
        connection.rollback()
        return False
    return True


def unlink_chat(connection, user_id):
    cursor = connection.execute("""
        UPDATE premium_telegram_links
        SET chat_id = NULL, link_token_hash = NULL, link_expires_at = NULL,
            opted_in = 0, updated_at = ?
        WHERE user_id = ?
    """, (_stamp(), user_id))
    connection.commit()
    return cursor.rowcount > 0


def opt_out_chat(connection, chat_id):
    cursor = connection.execute("""
        UPDATE premium_telegram_links
        SET chat_id = NULL, opted_in = 0, updated_at = ?
        WHERE chat_id = ?
    """, (_stamp(), str(chat_id)))
    connection.commit()
    return cursor.rowcount > 0


def link_status(connection, user_id):
    row = connection.execute("""
        SELECT chat_id, linked_at, opted_in FROM premium_telegram_links
        WHERE user_id = ?
    """, (user_id,)).fetchone()
    if row is None:
        return {"linked": False, "opted_in": False}
    return {
        "linked": bool(row["chat_id"]) and bool(row["opted_in"]),
        "opted_in": bool(row["opted_in"]),
        "linked_at": row["linked_at"],
    }


def _bot_token():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("Telegram delivery is not configured.")
    return token


def telegram_webhook_secret():
    return os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip()


def process_telegram_update(connection, update):
    """Accept only explicit /start token linking and /stop opt-out messages."""
    if not isinstance(update, dict):
        return {"status": "ignored"}
    message = update.get("message")
    if not isinstance(message, dict):
        return {"status": "ignored"}
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    text = message.get("text", "")
    if not isinstance(text, str) or chat_id is None:
        return {"status": "ignored"}
    command = text.strip().split()
    if not command:
        return {"status": "ignored"}
    if command[0].split("@", 1)[0] == "/stop":
        opt_out_chat(connection, chat_id)
        return {"status": "opted_out"}
    if command[0].split("@", 1)[0] == "/start" and len(command) == 2:
        linked = link_chat_with_token(connection, command[1], chat_id)
        return {"status": "linked" if linked else "invalid_or_expired_link"}
    return {"status": "ignored"}


def _telegram_send(chat_id, message, *, client_factory=httpx.Client):
    token = _bot_token()
    with client_factory(timeout=20) as client:
        response = client.post(
            "https://api.telegram.org/bot" + token + "/sendMessage",
            json={"chat_id": str(chat_id), "text": message, "disable_web_page_preview": True},
        )
        response.raise_for_status()
        payload = response.json()
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        raise RuntimeError("Telegram did not confirm message delivery.")
    return True


def deliver_to_active_subscribers(connection, message, delivery_key, *, sender=_telegram_send):
    """Send one deduplicated message only to currently entitled, opted-in customers."""
    if not isinstance(message, str) or not message.strip() or len(message) > 3900:
        raise ValueError("Telegram message must contain 1–3900 characters.")
    if not isinstance(delivery_key, str) or not delivery_key.strip() or len(delivery_key) > 180:
        raise ValueError("A stable delivery key is required.")
    now = _stamp()
    recipients = connection.execute("""
        SELECT u.user_id, l.chat_id
        FROM premium_users u
        JOIN premium_telegram_links l ON l.user_id = u.user_id
        JOIN premium_subscriptions s ON s.user_id = u.user_id
        WHERE l.opted_in = 1 AND l.chat_id IS NOT NULL
          AND s.status = 'active' AND s.starts_at <= ? AND s.ends_at > ?
        GROUP BY u.user_id, l.chat_id
    """, (now, now)).fetchall()
    counts = {"eligible": len(recipients), "sent": 0, "failed": 0, "duplicate": 0}
    for recipient in recipients:
        user_id, chat_id = recipient["user_id"], recipient["chat_id"]
        delivery_id = secrets.token_hex(16)
        try:
            cursor = connection.execute("""
                INSERT INTO premium_telegram_deliveries
                    (delivery_id, user_id, delivery_key, status, created_at, updated_at)
                VALUES (?, ?, ?, 'sending', ?, ?)
                ON CONFLICT(user_id, delivery_key) DO NOTHING
            """, (delivery_id, user_id, delivery_key, now, now))
            connection.commit()
        except Exception:
            connection.rollback()
            counts["failed"] += 1
            continue
        if cursor.rowcount == 0:
            # A known failed delivery is retryable; sent or in-flight rows are not.
            retry = connection.execute("""
                UPDATE premium_telegram_deliveries
                SET status = 'sending', error_code = NULL, updated_at = ?
                WHERE user_id = ? AND delivery_key = ? AND status = 'failed'
            """, (_stamp(), user_id, delivery_key))
            connection.commit()
            if retry.rowcount != 1:
                counts["duplicate"] += 1
                continue
        try:
            sender(chat_id, message)
            connection.execute("""
                UPDATE premium_telegram_deliveries
                SET status = 'sent', error_code = NULL, updated_at = ?
                WHERE user_id = ? AND delivery_key = ?
            """, (_stamp(), user_id, delivery_key))
            connection.commit()
            counts["sent"] += 1
        except Exception as error:
            # Do not persist provider response text; it may contain private metadata.
            connection.execute("""
                UPDATE premium_telegram_deliveries
                SET status = 'failed', error_code = ?, updated_at = ?
                WHERE user_id = ? AND delivery_key = ?
            """, (type(error).__name__[:80], _stamp(), user_id, delivery_key))
            connection.commit()
            counts["failed"] += 1
    return counts


def verify_delivery_token(supplied):
    expected = os.getenv("SPORTS_MACHINE_TELEGRAM_DELIVERY_TOKEN", "").strip()
    return bool(expected and isinstance(supplied, str) and hmac.compare_digest(expected, supplied))


def build_premium_slip_message(result, *, max_slips=5):
    """Render Sports Machine's own concise proposal summary, never raw provider payloads."""
    if not isinstance(result, dict):
        raise ValueError("A generated proposal result is required.")
    slips = result.get("slips")
    if not isinstance(slips, list) or not slips:
        return None
    generated = str(result.get("generated_at", ""))
    lines = [
        "SPORTS MACHINE PREMIUM",
        "Multi-sport proposal update",
        "Generated: " + (generated[:19].replace("T", " ") + " UTC" if generated else "time unavailable"),
        "Proposals: " + str(len(slips)) + " | Candidates: " + str(result.get("candidate_count", 0)),
        "",
    ]
    for slip in slips[:max_slips]:
        lines.append(
            "SLIP " + str(slip.get("slip_number", "?"))
            + " · " + str(slip.get("leg_count", len(slip.get("legs", [])))) + " legs"
            + " · combined odds " + str(slip.get("combined_odds", "n/a"))
        )
        probability = slip.get("estimated_probability")
        if isinstance(probability, (int, float)):
            lines.append("Market-consensus product: " + format(probability * 100, ".1f") + "%")
        for leg in slip.get("legs", []):
            event = str(leg.get("participant_a", "?")) + " vs " + str(leg.get("participant_b", "?"))
            lines.append(
                "• " + str(leg.get("sport_name", leg.get("sport", "Sport")))
                + " | " + event
                + " | " + str(leg.get("selection", "?"))
                + " (" + str(leg.get("market", "market")) + ")"
                + " @ " + str(leg.get("odds", "n/a"))
                + " | " + str(leg.get("bookmaker_count", "?")) + " books"
            )
        lines.append("")
    if len(slips) > max_slips:
        lines.append("Additional proposals are available in your Premium account.")
    lines.extend([
        "Human review required. No bets are placed.",
        "Consensus is not a validated prediction; combined probability assumes independence.",
    ])
    message = "\\n".join(lines)
    if len(message) > 3900:
        message = message[:3880].rsplit("\\n", 1)[0] + "\\n… Open your account for details."
    return message
