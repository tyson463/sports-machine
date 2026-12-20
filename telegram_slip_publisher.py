"""Publish curated, two- or three-leg Sports Machine proposals to Telegram.

This publisher rejects slips outside the configured two-to-three-leg range.
It distinguishes multi-bookmaker research prices from bookmaker-specific booking-code prices.
The verified-code stream may use stale research quotes only as fixture/selection hints;
the bookmaker must independently confirm current markets, strict resolution, and load-back.
It never places bets.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import urllib.error
import urllib.request

from event_identity import canonical_event_id
from market_model_registry import get_validated_market_model


def _has_validated_independent_model(slip):
    """Require a registry-approved, odds-independent model probability on every leg."""
    legs = slip.get("legs") if isinstance(slip, dict) else None
    if not isinstance(legs, list) or len(legs) not in (2, 3):
        return False
    for leg in legs:
        if not isinstance(leg, dict):
            return False
        if leg.get("probability_source") != "independent_model":
            return False
        probability = leg.get("model_probability")
        if (
            isinstance(probability, bool)
            or not isinstance(probability, (int, float))
            or not 0 < float(probability) < 1
        ):
            return False
        model = get_validated_market_model(
            leg.get("model_version"),
            leg.get("sport"),
            leg.get("competition_id"),
            leg.get("market"),
        )
        if model is None:
            return False
    return True


def _canonical_fixture_id(leg):
    """Identify the real fixture independently of provider-specific event IDs."""
    return canonical_event_id(
        leg.get("sport") or leg.get("sport_name"),
        leg.get("competition_id") or leg.get("competition"),
        leg.get("participant_a"),
        leg.get("participant_b"),
        leg.get("kickoff"),
    )


def _utc(value):
    if not value:
        return "Not supplied"
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return "Not supplied"
        return parsed.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (TypeError, ValueError):
        return "Not supplied"


def _parse_aware_time(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return None
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _validate_slip_for_publish(slip, *, now=None, max_age_minutes=15,
                               kickoff_buffer_minutes=5, require_fresh_prices=True):
    """Validate fixture identity/timing; optionally require fresh research prices.

    Booking-code mode deliberately does not trust research-feed prices. The
    bookmaker adapter must independently find the exact live fixture and market,
    resolve every pick with odds changes disabled, and verify code load-back.
    """
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Publication clock must be timezone-aware.")
    now = now.astimezone(timezone.utc)
    legs = slip.get("legs")
    if not isinstance(legs, list) or len(legs) not in (2, 3) or slip.get("leg_count") != len(legs):
        raise ValueError("Only slips containing two or three legs may be published.")

    cutoff = now - timedelta(minutes=max_age_minutes)
    kickoff_floor = now + timedelta(minutes=kickoff_buffer_minutes)
    event_ids = []
    fixture_ids = []
    for leg in legs:
        event_id = leg.get("event_id")
        if not event_id:
            raise ValueError("A leg is missing its provider fixture ID.")
        event_ids.append(str(event_id))
        try:
            fixture_ids.append(_canonical_fixture_id(leg))
        except ValueError as error:
            raise ValueError("A leg is missing canonical fixture identity data.") from error
        checked_at = _parse_aware_time(leg.get("price_checked_at"))
        kickoff = _parse_aware_time(leg.get("kickoff"))
        if require_fresh_prices and (checked_at is None or checked_at < cutoff or checked_at > now):
            raise ValueError("A leg has a missing, stale, or future price timestamp.")
        if kickoff is None or kickoff <= kickoff_floor:
            raise ValueError("A fixture has started or is too close to kickoff.")
    if len(set(event_ids)) != len(legs) or len(set(fixture_ids)) != len(legs):
        raise ValueError("A slip must contain distinct fixtures; provider IDs cannot disguise a repeated match.")


def _format_slip(slip, generated_at, booking=None):
    legs = slip.get("legs")
    if not isinstance(legs, list) or len(legs) not in (2, 3) or slip.get("leg_count") != len(legs):
        raise ValueError("Only slips containing two or three legs may be published.")
    lines = [
        f"SPORTS MACHINE | {len(legs)}-LEG SLIP",
        f"Slip #{slip.get('slip_number', '?')}  •  Combined odds: {slip.get('combined_odds', 'n/a')}",
        f"Odds tier: {slip.get('odds_tier', 'STANDARD_OR_UNCLASSIFIED')}",
        f"Market estimate band: {slip.get('market_estimate_band', 'NOT_CLASSIFIED')} (not independently calibrated)",
        f"Generated: {_utc(generated_at)}",
        "",
    ]
    if isinstance(slip.get("estimated_probability"), (int, float)):
        lines.insert(4, f"Combined market estimate: {slip['estimated_probability']:.2%} (assumes leg independence)")
    for index, leg in enumerate(legs, 1):
        required = ("sport_name", "competition", "participant_a", "participant_b",
                    "market", "selection", "odds", "kickoff")
        if any(leg.get(key) in (None, "") for key in required):
            raise ValueError("A leg is missing required fixture, market, odds, or kickoff data.")
        line_markets = {
            "totals", "period_totals", "game_totals", "match_totals",
            "quarter_totals", "spread", "spreads", "handicap",
            "asian_handicap", "game_handicap", "point_spread",
            "puck_line", "run_line", "total_games",
        }
        if str(leg["market"]).lower() in line_markets and leg.get("point") is None:
            raise ValueError("A line-based market is missing its handicap/total point.")
        probability_label = (
            "Single-book estimate"
            if leg.get("probability_source") == "single_bookmaker_no_vig_implied_probability"
            else "Market consensus"
        )
        books = leg.get("bookmakers")
        if not isinstance(books, list) or not books:
            books_text = f"{leg.get('bookmaker_count', 0)} bookmaker(s); names unavailable"
        else:
            books_text = ", ".join(str(book) for book in books)
        lines.extend([
            f"{index}. {leg['sport_name']} | {leg['competition']}",
            f"   {leg['participant_a']} vs {leg['participant_b']}",
            f"   {leg['market']}: {leg['selection']}"
            + (f" (line {leg['point']})" if leg.get("point") is not None else "")
            + f" @ {leg['odds']}",
            f"   Kickoff: {_utc(leg['kickoff'])}",
            f"   Price checked: {_utc(leg.get('price_checked_at'))}",
            f"   Price sources: {books_text}",
            *([f"   Best available price: {leg['best_price_bookmaker']}"] if leg.get("best_price_bookmaker") else []),
            *([f"   {probability_label}: {leg['market_consensus_probability']:.1%} ({leg.get('market_consensus_band', 'UNCLASSIFIED')})"] if isinstance(leg.get("market_consensus_probability"), (int, float)) else []),
            *([f"   Price signal: {leg['market_price_edge']:+.1%} vs market consensus"] if isinstance(leg.get("market_price_edge"), (int, float)) else []),
            f"   Match intensity: {leg.get('match_intensity_score')} / 100" if leg.get("match_intensity_status") == "ASSESSED" else "   Match intensity: NOT ASSESSED",
            "",
        ])
    if booking and booking.get("verified") and booking.get("code"):
        provider = str(booking.get("provider") or "Manage Bet Codes")
        bookmaker = str(booking.get("bookmaker") or "FanSport")
        if bookmaker.casefold() == "fansport":
            code_label = "FANSPORT BOOKING CODE: "
        else:
            code_label = "VERIFIED BOOKING CODE (" + provider + "): "
        lines.extend([
            code_label + str(booking["code"]),
            "Bookmaker: " + bookmaker + " | Code verified by bookmaker slip load-back.",
            *([str(bookmaker) + " combined odds: " + str(booking["total_odds"])] if booking.get("total_odds") else []),
            "Leg odds above are the Sports Machine multi-bookmaker research snapshot; this code uses " + bookmaker + "'s own slip prices.",
            "",
        ])
    else:
        lines.extend([
            "BOOKING CODE: NOT GENERATED",
            "Reason: " + str((booking or {}).get("error", "No configured booking-code provider returned a verified code.")),
            "",
        ])
    for extra in booking.get("additional_codes", []) if isinstance(booking, dict) else []:
        if isinstance(extra, dict) and extra.get("verified") is True and extra.get("code"):
            lines.extend([
                "VERIFIED BOOKING CODE (" + str(extra.get("bookmaker") or "other bookmaker") + "): " + str(extra["code"]),
                "Source: " + str(extra.get("provider") or "conversion provider")
                + " | All " + str(extra.get("selection_count")) + " selections retained.",
                *(["Load slip: " + str(extra["target_url"])] if extra.get("target_url") else []),
                "",
            ])
    lines.extend([
        "Research proposal only • Human review required • No bets are placed.",
        "Research odds are a multi-bookmaker snapshot, not a guarantee or validated prediction.",
    ])
    message = "\n".join(lines)
    if len(message) > 3900:
        raise ValueError("Slip message exceeds Telegram's safe message limit.")
    return message


def _slip_fingerprint(slip):
    event_ids = [str(leg.get("event_id") or "") for leg in slip["legs"]]
    fixture_ids = sorted(_canonical_fixture_id(leg) for leg in slip["legs"])
    if (len(event_ids) not in (2, 3) or not all(event_ids) or len(set(event_ids)) != len(event_ids)
            or len(fixture_ids) != len(event_ids) or len(set(fixture_ids)) != len(fixture_ids)):
        raise ValueError("Idempotency requires two or three distinct fixtures.")
    canonical = json.dumps(fixture_ids, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _load_ledger(path):
    path = Path(path)
    if not path.exists():
        return {"version": 1, "published": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise ValueError("Telegram publication ledger is unreadable; refusing to risk duplicates.")
    if not isinstance(data, dict) or not isinstance(data.get("published"), list):
        raise ValueError("Telegram publication ledger is invalid; refusing to risk duplicates.")
    # Migrate the original seeded ledger format only when every row has a
    # complete three-fixture fingerprint. This preserves duplicate protection.
    if "version" not in data:
        for item in data["published"]:
            event_ids = item.get("event_ids") if isinstance(item, dict) else None
            if (not isinstance(event_ids, list) or len(event_ids) not in (2, 3)
                    or len(set(map(str, event_ids))) != len(event_ids)
                    or not item.get("fingerprint")):
                raise ValueError("Legacy Telegram ledger cannot be safely migrated; refusing to risk duplicates.")
        data["version"] = 1
    if data.get("version") != 1:
        raise ValueError("Telegram publication ledger version is unsupported; refusing to risk duplicates.")
    return data


def _save_ledger(path, ledger):
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(ledger, indent=2, sort_keys=True), encoding="utf-8")
    temporary.replace(path)


class _TelegramMessage(str):
    """String-compatible Telegram body carrying optional copy-button metadata."""
    def __new__(cls, value, booking=None):
        instance = super().__new__(cls, value)
        instance.booking = booking
        return instance


def _send(token, chat_id, message):
    booking = getattr(message, "booking", None)
    payload_data = {
        "chat_id": chat_id,
        "text": str(message),
        "disable_web_page_preview": True,
    }
    # Telegram's copy_text inline-keyboard button makes the verified booking
    # code directly tappable on supported Telegram clients.
    if isinstance(booking, dict) and booking.get("verified") and booking.get("code"):
        code = str(booking["code"]).strip()
        if code:
            payload_data["reply_markup"] = {
                "inline_keyboard": [[{
                    "text": "📋 Copy booking code",
                    "copy_text": {"text": code},
                }]]
            }
    payload = json.dumps(payload_data).encode()
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            result = json.loads(response.read().decode())
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"Telegram rejected the message (HTTP {error.code}).") from None
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise RuntimeError("Telegram did not confirm message delivery.")
    return result.get("result", {}).get("message_id")



def _configured_api_keys(primary_name, plural_name):
    """Read one or more independently credited provider accounts, preserving priority."""
    values = []
    for name in (primary_name, plural_name):
        raw = os.getenv(name, "")
        raw = raw.replace("\n", ",").replace(";", ",")
        values.extend(part.strip() for part in raw.split(",") if part.strip())
    return list(dict.fromkeys(values))


def _safe_booking_error(error):
    """Keep useful provider diagnostics while redacting every configured credential."""
    detail = str(error)
    for name in (
        "FANSPORT_MBC_API_KEY", "FANSPORT_MBC_API_KEYS",
        "MYBETCODE_API_KEY", "MYBETCODE_API_KEYS", "TELEGRAM_BOT_TOKEN",
        "SPORTS_MACHINE_INGEST_TOKEN", "ODDSPAPI_API_KEY",
    ):
        raw = os.getenv(name, "").replace("\n", ",").replace(";", ",")
        for secret in (part.strip() for part in raw.split(",") if part.strip()):
            detail = detail.replace(secret, "[redacted]")
    return detail[:700]


def _booking_key_id(api_key):
    return hashlib.sha256(str(api_key).encode("utf-8")).hexdigest()[:16]


def _load_booking_cooldowns(path):
    """Legacy compatibility: local cooldown files are intentionally ignored.

    Provider-enforced rate limits and per-run blocked-key guards remain active.
    A stale local 24-hour cooldown must never suppress a fresh approved run.
    """
    return {"version": 1, "providers": {}}


def _save_booking_cooldowns(path, cooldowns):
    """Do not persist local cooldowns between runs."""
    return None


def _load_booking_code_cache(path):
    """Load private verified-code cache and discard expired entries."""
    path = Path(path)
    if not path.exists():
        return {"version": 1, "codes": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"version": 1, "codes": {}}
    raw = data.get("codes", {}) if isinstance(data, dict) else {}
    now = datetime.now(timezone.utc)
    cleaned = {}
    if isinstance(raw, dict):
        for fingerprint, entry in raw.items():
            if not isinstance(entry, dict):
                continue
            created = _parse_aware_time(entry.get("created_at"))
            status = str(entry.get("delivery_status") or "ready")
            if not created or created < now - timedelta(days=7):
                continue
            expires = _parse_aware_time(entry.get("expires_at"))
            if status in {"pending", "unknown", "sent"}:
                cleaned[str(fingerprint)] = entry
            elif expires and expires > now and created > now - timedelta(hours=12):
                cleaned[str(fingerprint)] = entry
    return {"version": 1, "codes": cleaned}


def _save_booking_code_cache(path, cache):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "codes": cache.get("codes", {}),
    }
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\\n", encoding="utf-8")


def _booking_cache_expiry(slip):
    now = datetime.now(timezone.utc)
    kickoffs = [
        parsed for parsed in (_parse_aware_time(leg.get("kickoff")) for leg in slip.get("legs", []))
        if parsed is not None
    ]
    if not kickoffs:
        return (now + timedelta(hours=1)).isoformat()
    return min(now + timedelta(hours=12), min(kickoffs) - timedelta(minutes=5)).isoformat()


def _booking_is_verified(booking):
    return isinstance(booking, dict) and booking.get("verified") is True and bool(booking.get("code"))


def _attempt_booking_code(slip, blocked_keys=None, cooldowns=None):
    """Rotate provider keys; honor rate limits for this run without persistent local cooldowns."""
    if os.getenv("ATTEMPT_BOOKING_CODE", "false").strip().lower() != "true":
        return {"verified": False, "error": "Booking-code lookup is disabled for this stream."}, []
    blocked_keys = blocked_keys if isinstance(blocked_keys, dict) else {}
    blocked_keys.setdefault("Manage Bet Codes", set())
    blocked_keys.setdefault("MyBetCode", set())
    cooldowns = cooldowns if isinstance(cooldowns, dict) else {"version": 1, "providers": {}}
    cooldowns.setdefault("providers", {})
    failures = []
    booking = None

    # Free no-login BetPawa Kenya share-code route. It is opt-in until the
    # read-only regional API probe succeeds; the adapter verifies all three loaded selections and their market types.
    if os.getenv("BETPAWA_DIRECT_BOOKING_ENABLED", "false").strip().lower() == "true":
        active_cooldowns = cooldowns["providers"].setdefault("BetPawa Direct Kenya", {})
        cooldown_key = "global_v2"
        if cooldown_key in active_cooldowns:
            failures.append({
                "provider": "BetPawa Direct Kenya",
                "error": "Provider is cooling down after an unverified booking write; no duplicate write attempted.",
            })
        else:
            try:
                from betpawa_direct_booking import create_betpawa_kenya_booking_code
                booking = create_betpawa_kenya_booking_code(slip)
                if _booking_is_verified(booking):
                    return booking, failures
            except Exception as error:
                safe_error = _safe_booking_error(error)
                failures.append({
                    "provider": "BetPawa Direct Kenya",
                    "error": safe_error,
                })
                if "booking write attempted" in safe_error.casefold():
                    active_cooldowns[cooldown_key] = (
                        datetime.now(timezone.utc) + timedelta(hours=1)
                    ).isoformat()

    # SportyBet direct booking is enabled only when the production workflow's
    # read-only Kenya regional probe succeeds. BetPawa remains opt-in pending
    # explicit operator authorization for automated share-code creation.
    if os.getenv("SPORTYBET_DIRECT_BOOKING_ENABLED", "false").strip().lower() == "true":
        try:
            from sportybet_direct_booking import create_sportybet_booking_code
            booking = create_sportybet_booking_code(slip)
            if _booking_is_verified(booking):
                return booking, failures
        except Exception as error:
            failures.append({
                "provider": "SportyBet Direct Kenya",
                "error": _safe_booking_error(error),
            })

    fansport_keys = _configured_api_keys("FANSPORT_MBC_API_KEY", "FANSPORT_MBC_API_KEYS")
    if not fansport_keys:
        failures.append({"provider": "Manage Bet Codes", "error": "API key is not configured."})
    else:
        from booking_provider_adapters import ManageBetCodesProvider
        provider_adapter = ManageBetCodesProvider()
        active_cooldowns = cooldowns["providers"].setdefault("Manage Bet Codes", {})
        for key in fansport_keys:
            key_id = _booking_key_id(key)
            if key in blocked_keys["Manage Bet Codes"]:
                failures.append({
                    "provider": "Manage Bet Codes",
                    "key_id": key_id,
                    "skip_reason": "blocked_after_provider_response_in_this_run",
                    "error": "Key was blocked after an earlier provider response; no repeat request attempted.",
                })
                continue
            attempt = provider_adapter.create_booking_code(slip, key)
            if attempt.verified:
                booking = dict(attempt.booking)
                break
            safe_error = _safe_booking_error(RuntimeError(attempt.error or attempt.status.value))
            failures.append({"provider": "Manage Bet Codes", "error": safe_error})
            if attempt.stop_fallback:
                booking = {"verified": False, "error": safe_error, "stop_run": True}
                break
            if any(marker in safe_error for marker in (
                "HTTP 401", "HTTP 403", "HTTP 429", "usable credit(s) remaining",
                "credit balance could not be verified",
            )):
                blocked_keys["Manage Bet Codes"].add(key)

    if not _booking_is_verified(booking) and not (
        isinstance(booking, dict) and booking.get("stop_run") is True
    ):
        if os.getenv("MYBETCODE_LIVE_BOOKING_ENABLED", "false").strip().lower() != "true":
            failures.append({
                "provider": "MyBetCode",
                "error": "Live booking is disabled: the configured API Free plan supports test-mode keys only.",
            })
        else:
            mybetcode_keys = _configured_api_keys("MYBETCODE_API_KEY", "MYBETCODE_API_KEYS")
            if not mybetcode_keys:
                failures.append({"provider": "MyBetCode", "error": "API key is not configured."})
            else:
                from booking_provider_adapters import MyBetCodeProvider
                provider_adapter = MyBetCodeProvider()
                for key in mybetcode_keys:
                    key_id = _booking_key_id(key)
                    if key in blocked_keys["MyBetCode"]:
                        failures.append({
                            "provider": "MyBetCode",
                            "key_id": key_id,
                            "skip_reason": "blocked_after_provider_response_in_this_run",
                            "error": "Key was blocked after an earlier provider response; no repeat request attempted.",
                        })
                        continue
                    attempt = provider_adapter.create_booking_code(slip, key)
                    if attempt.verified:
                        booking = dict(attempt.booking)
                        break
                    safe_error = _safe_booking_error(RuntimeError(attempt.error or attempt.status.value))
                    failures.append({"provider": "MyBetCode", "error": safe_error})
                    if attempt.stop_fallback:
                        booking = {"verified": False, "error": safe_error, "stop_run": True}
                        break
                    if any(marker in safe_error for marker in (
                        "HTTP 401", "HTTP 403", "HTTP 429", "Rate limit exceeded",
                    )):
                        blocked_keys["MyBetCode"].add(key)

    # Optional free-tier fan-out: convert a verified SportyBet code to Melbet.
    # Check remaining quota before the single conversion POST; reject partial conversions.
    argbet_key = os.getenv("ARGBET_API_KEY", "").strip()
    if _booking_is_verified(booking) and argbet_key:
        try:
            from argbet_conversion import convert_verified_code
            source = dict(booking)
            if not source.get("bookmaker_key"):
                source["bookmaker_key"] = {
                    "SportyBet Kenya": "sportybet",
                    "SportyBet": "sportybet",
                    "sportybet:ke": "sportybet",
                    "sportybet_ke": "sportybet",
                }.get(str(source.get("bookmaker") or "").strip().casefold(), "")
            converted = convert_verified_code(
                source, "melbet", expected_legs=len(slip.get("legs") or []),
                api_key=argbet_key,
            )
            booking.setdefault("additional_codes", []).append(converted)
        except Exception as error:
            failures.append({
                "provider": "Argb​​et → Melbet".replace("\u200b", ""),
                "error": _safe_booking_error(error),
            })

    if not _booking_is_verified(booking) and not (
        isinstance(booking, dict) and booking.get("stop_run") is True
    ):
        summary = " | ".join(
            item["provider"] + ": " + item["error"] for item in failures
        )
        booking = {"verified": False, "error": summary or "All configured booking API keys are quota-limited for this run."}
    return booking, failures


def main():
    report = {
        "destination": "business_telegram",
        "status": "not_configured",
        "messages_sent": 0,
        "slips_available": 0,
        "slips_rejected_not_three_legs": 0,
        "slips_rejected_stale_or_invalid": 0,
        "slips_rejected_stale_price": 0,
        "slips_rejected_invalid_timing": 0,
        "slips_skipped_duplicate": 0,
        "slips_skipped_fansport_unavailable": 0,
        "slips_skipped_booking_attempt_limit": 0,
        "slips_skipped_booking_attempt_disabled": 0,
        "booking_errors": [],
        "booking_code_attempts": 0,
        "booking_attempts_stopped_ambiguous": 0,
        "message_ids": [],
        "run_id": os.getenv("GITHUB_RUN_ID", ""),
    }
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    source = Path(os.getenv("SLIPS_JSON", "automatic_multi_sport_slips.json"))
    report_path = Path(os.getenv("TELEGRAM_DELIVERY_REPORT", "telegram_slip_delivery.json"))
    ledger_path = Path(os.getenv("TELEGRAM_PUBLISHED_LEDGER", "telegram_published_slips.json"))
    cache_path = Path(os.getenv("BOOKING_CODE_CACHE_FILE", "booking_code_cache.json"))
    code_cache = _load_booking_code_cache(cache_path)
    report.setdefault("booking_codes_created", 0)
    report.setdefault("booking_code_cache_hits", 0)
    report.setdefault("slips_skipped_delivery_unknown", 0)
    queue_state = None
    try:
        if not token or not chat_id:
            report["message"] = "TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is not configured."
        elif (
            not source.exists()
            and os.getenv("DAILY_SLIP_QUEUE_ENABLED", "false").strip().lower() != "true"
        ):
            report.update(status="missing_slip_data", message="Automatic slip JSON was not produced.")
            raise RuntimeError(report["message"])
        else:
            max_quote_age_minutes = int(os.getenv("MAX_QUOTE_AGE_MINUTES", "15"))
            if not 1 <= max_quote_age_minutes <= 525600:
                raise ValueError("MAX_QUOTE_AGE_MINUTES must be between 1 and 525600.")
            queue_enabled = os.getenv("DAILY_SLIP_QUEUE_ENABLED", "false").strip().lower() == "true"
            queue_path = Path(os.getenv("DAILY_SLIP_QUEUE_JSON", "daily_slip_queue.json"))
            if queue_enabled:
                from daily_slip_queue import prepare_daily_queue
                queue_state = prepare_daily_queue(
                    source,
                    queue_path,
                    ledger_path,
                    force_rebuild=os.getenv("REBUILD_DAILY_QUEUE", "false").strip().lower() == "true",
                    max_quote_age_minutes=min(max_quote_age_minutes, 1440),
                )
                slips = [
                    item["slip"] for item in queue_state["items"]
                    if isinstance(item, dict) and item.get("status") == "pending"
                    and isinstance(item.get("slip"), dict)
                ]
                data = {"generated_at": queue_state.get("generated_at"), "slips": slips}
                report["daily_queue_date"] = queue_state.get("active_date")
                report["daily_queue_pending"] = len(slips)
                report["daily_queue_total"] = len(queue_state.get("items", []))
            else:
                if not source.exists():
                    report.update(status="missing_slip_data", message="Automatic slip JSON was not produced.")
                    raise RuntimeError(report["message"])
                data = json.loads(source.read_text(encoding="utf-8"))
                slips = data.get("slips", [])
                if not isinstance(slips, list):
                    raise ValueError("Slip response has an invalid slips collection.")
            report["slips_available"] = len(slips)
            ledger = _load_ledger(ledger_path)
            published_fingerprints = {
                item.get("fingerprint") for item in ledger["published"]
                if isinstance(item, dict) and item.get("fingerprint")
            }
            report["max_quote_age_minutes"] = max_quote_age_minutes
            max_booking_attempts = int(os.getenv("MAX_BOOKING_CODE_ATTEMPTS_PER_RUN", "10"))
            if not 1 <= max_booking_attempts <= 10:
                raise ValueError("MAX_BOOKING_CODE_ATTEMPTS_PER_RUN must be between 1 and 10.")
            report["max_booking_code_attempts_per_run"] = max_booking_attempts
            require_code = os.getenv("REQUIRE_VERIFIED_BOOKING_CODE",
                os.getenv("REQUIRE_FANSPORT_BOOKING_CODE", "false")).strip().lower() == "true"
            require_validated_model = os.getenv("REQUIRE_VALIDATED_MODEL_FOR_BOOKING", "false").strip().lower() == "true"
            report["validated_independent_model_required"] = require_validated_model
            report["slips_rejected_unvalidated_model"] = 0
            # A booking-code stream treats research odds only as a fixture/selection
            # discovery hint. The bookmaker's own current market is authoritative.
            require_fresh_research_prices = not require_code
            report["research_price_freshness_required"] = require_fresh_research_prices
            publishable = []
            for slip in slips:
                if require_validated_model and not _has_validated_independent_model(slip):
                    report["slips_rejected_unvalidated_model"] += 1
                    continue
                legs = slip.get("legs") if isinstance(slip, dict) else None
                if not isinstance(legs, list) or len(legs) not in (2, 3) or slip.get("leg_count") != len(legs):
                    report["slips_rejected_not_three_legs"] += 1
                    continue
                try:
                    _validate_slip_for_publish(
                        slip,
                        max_age_minutes=max_quote_age_minutes,
                        require_fresh_prices=require_fresh_research_prices,
                    )
                except ValueError as validation_error:
                    report["slips_rejected_stale_or_invalid"] += 1
                    if "price timestamp" in str(validation_error):
                        report["slips_rejected_stale_price"] += 1
                    else:
                        report["slips_rejected_invalid_timing"] += 1
                    if queue_enabled:
                        from daily_slip_queue import mark_queue_item
                        mark_queue_item(
                            queue_path, _slip_fingerprint(slip), "expired",
                            reason=str(validation_error),
                        )
                    continue
                fingerprint = _slip_fingerprint(slip)
                if fingerprint in published_fingerprints:
                    report["slips_skipped_duplicate"] += 1
                    continue
                publishable.append((slip, fingerprint))
            if not publishable:
                if report["slips_skipped_duplicate"]:
                    message = (
                        "Eligible two- or three-leg proposal(s) were already published; duplicate "
                        "protection prevented another message. No new slip was sent."
                    )
                elif (
                    queue_enabled and isinstance(queue_state, dict)
                    and queue_state.get("items")
                    and not any(item.get("status") == "pending" for item in queue_state["items"] if isinstance(item, dict))
                ):
                    counts = {
                        status: sum(1 for item in queue_state["items"]
                                    if isinstance(item, dict) and item.get("status") == status)
                        for status in ("sent", "unknown", "expired")
                    }
                    message = (
                        "No new pending two- or three-leg proposal is available. The rolling queue "
                        f"contains {counts['sent']} sent, {counts['unknown']} uncertain, and "
                        f"{counts['expired']} expired item(s); no duplicate was sent."
                    )
                else:
                    message = (
                        "No proposal passed the two-to-three-leg, distinct-fixture, fresh-price "
                        "and future-kickoff checks; nothing was published. "
                        f"Stale/missing price timestamps: {report['slips_rejected_stale_price']}; "
                        f"invalid fixture timing: {report['slips_rejected_invalid_timing']}."
                    )
                report.update(status="no_qualifying_slips", message=message)
            else:
                blocked_booking_keys = {"Manage Bet Codes": set(), "MyBetCode": set()}
                cooldowns_path = Path(os.getenv(
                    "BOOKING_PROVIDER_COOLDOWNS_FILE", "booking_provider_cooldowns.json"
                ))
                booking_cooldowns = _load_booking_cooldowns(cooldowns_path)
                for slip, fingerprint in publishable:
                    cache_entry = code_cache["codes"].get(fingerprint)
                    booking = None
                    if isinstance(cache_entry, dict):
                        delivery_status = str(cache_entry.get("delivery_status") or "ready")
                        cached_booking = cache_entry.get("booking")
                        if delivery_status in {"pending", "unknown"}:
                            retry_unknown = os.getenv("ALLOW_RETRY_UNKNOWN_TELEGRAM_DELIVERY", "false").strip().lower() == "true"
                            if not retry_unknown:
                                report["slips_skipped_delivery_unknown"] += 1
                                continue
                            cache_entry["delivery_status"] = "ready"
                        elif delivery_status == "sent":
                            report["slips_skipped_duplicate"] += 1
                            continue
                        expires = _parse_aware_time(cache_entry.get("expires_at"))
                        created = _parse_aware_time(cache_entry.get("created_at"))
                        if (delivery_status == "ready" and expires and expires > datetime.now(timezone.utc)
                                and created and created > datetime.now(timezone.utc) - timedelta(hours=12)
                                and _booking_is_verified(cached_booking)):
                            booking = cached_booking
                            report["booking_code_cache_hits"] += 1
                        else:
                            code_cache["codes"].pop(fingerprint, None)
                            cache_entry = None
                    attempt_booking_code = os.getenv("ATTEMPT_BOOKING_CODE", "false").strip().lower() == "true"
                    if booking is None and attempt_booking_code:
                        if report["booking_code_attempts"] >= max_booking_attempts:
                            booking = {
                                "verified": False,
                                "error": "Per-run booking-code attempt limit reached.",
                            }
                        else:
                            report["booking_code_attempts"] += 1
                            booking, failures = _attempt_booking_code(
                                slip, blocked_booking_keys, booking_cooldowns
                            )
                            report["booking_errors"].extend(failures)
                            _save_booking_cooldowns(cooldowns_path, booking_cooldowns)
                        if isinstance(booking, dict) and booking.get("stop_run") is True:
                            report["booking_attempts_stopped_ambiguous"] += 1
                            report["slips_skipped_fansport_unavailable"] += 1
                            break
                        if _booking_is_verified(booking):
                            cache_entry = {
                                "booking": booking,
                                "created_at": datetime.now(timezone.utc).isoformat(),
                                "expires_at": _booking_cache_expiry(slip),
                                "delivery_status": "ready",
                                "event_ids": sorted(str(leg["event_id"]) for leg in slip["legs"]),
                            }
                            code_cache["codes"][fingerprint] = cache_entry
                            _save_booking_code_cache(cache_path, code_cache)
                            report["booking_codes_created"] += 1
                    elif booking is None:
                        booking = {"verified": False, "error": "Booking-code lookup was not enabled for this run; this slip is research only."}
                    if require_code and not (booking.get("verified") and booking.get("code")):
                        if not attempt_booking_code:
                            report["slips_skipped_booking_attempt_disabled"] += 1
                        elif booking.get("error") == "Per-run booking-code attempt limit reached.":
                            report["slips_skipped_booking_attempt_limit"] += 1
                        else:
                            report["slips_skipped_fansport_unavailable"] += 1
                        continue
                    if cache_entry and _booking_is_verified(booking):
                        cache_entry["delivery_status"] = "pending"
                        cache_entry["delivery_attempted_at"] = datetime.now(timezone.utc).isoformat()
                        _save_booking_code_cache(cache_path, code_cache)
                    message = _format_slip(slip, data.get("generated_at"), booking=booking)
                    ledger_item = {
                        "fingerprint": fingerprint,
                        "event_ids": sorted(str(leg["event_id"]) for leg in slip["legs"]),
                        "message_id": None,
                        "published_at": datetime.now(timezone.utc).isoformat(),
                        "slip": slip,
                        "delivery_state": "pending",
                        "booking_provider": booking.get("provider") if isinstance(booking, dict) else None,
                        "bookmaker": booking.get("bookmaker") if isinstance(booking, dict) else None,
                        "result_notified": False,
                        "leg_results": [],
                        "settlement_status": "PENDING",
                    }
                    # Save intent before Telegram's non-idempotent sendMessage call.
                    ledger["published"].append(ledger_item)
                    _save_ledger(ledger_path, ledger)
                    try:
                        message_id = _send(token, chat_id, _TelegramMessage(message, booking=booking))
                    except Exception as send_error:
                        ledger_item["delivery_state"] = "unknown"
                        ledger_item["delivery_error"] = type(send_error).__name__
                        ledger_item["delivery_updated_at"] = datetime.now(timezone.utc).isoformat()
                        _save_ledger(ledger_path, ledger)
                        if cache_entry and _booking_is_verified(booking):
                            cache_entry["delivery_status"] = "unknown"
                            cache_entry["delivery_error"] = type(send_error).__name__
                            _save_booking_code_cache(cache_path, code_cache)
                        if queue_enabled:
                            from daily_slip_queue import mark_queue_item
                            mark_queue_item(
                                queue_path, fingerprint, "unknown",
                                reason="Telegram send result was ambiguous; automatic retry blocked.",
                            )
                        raise
                    ledger_item.update({
                        "message_id": message_id,
                        "published_at": datetime.now(timezone.utc).isoformat(),
                        "delivery_state": "sent",
                    })
                    _save_ledger(ledger_path, ledger)
                    if cache_entry and _booking_is_verified(booking):
                        cache_entry["delivery_status"] = "sent"
                        cache_entry["message_id"] = message_id
                        cache_entry["delivered_at"] = datetime.now(timezone.utc).isoformat()
                        _save_booking_code_cache(cache_path, code_cache)
                    if queue_enabled:
                        from daily_slip_queue import mark_queue_item
                        mark_queue_item(queue_path, fingerprint, "sent", message_id=message_id)
                    report["messages_sent"] += 1
                    if message_id is not None:
                        report["message_ids"].append(message_id)
                    max_messages = max(1, int(os.getenv("MAX_TELEGRAM_MESSAGES_PER_RUN", "10")))
                    if report["messages_sent"] >= max_messages:
                        break
                if report["messages_sent"]:
                    report.update(status="sent", message="Telegram confirmed each two- or three-leg slip message.")
                elif report["slips_skipped_booking_attempt_disabled"]:
                    report.update(
                        status="booking_code_attempt_not_authorized",
                        message="No Telegram slip was published because booking-code creation was not authorized for this run. No booking provider was contacted.",
                    )
                elif report["slips_skipped_fansport_unavailable"] or report["slips_skipped_booking_attempt_limit"]:
                    limit_skips = report["slips_skipped_booking_attempt_limit"]
                    detail = (
                        f" {limit_skips} additional slip(s) were skipped because the per-run "
                        "booking-attempt limit was reached."
                        if limit_skips else ""
                    )
                    report.update(
                        status="no_verified_booking_code",
                        message=(
                            "Booking-code creation was attempted, but no configured provider "
                            "returned a verified code." + detail
                        ),
                    )
                else:
                    report.update(status="no_publishable_slips", message="No eligible slip was published.")
    except Exception as error:
        report.update(status="failed", message=str(error))
        report_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
        raise
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    print("Telegram slip delivery:", report["status"])
    if report.get("daily_queue_date"):
        print(
            "Daily queue:", report["daily_queue_date"],
            "| pending:", report.get("daily_queue_pending", 0),
            "| total:", report.get("daily_queue_total", 0),
        )
    print("Available:", report["slips_available"],
          "| rejected invalid leg count:", report["slips_rejected_not_three_legs"],
          "| sent:", report["messages_sent"])
    if report["status"] == "not_configured":
        raise SystemExit(report["message"])
    return report


if __name__ == "__main__":
    main()
