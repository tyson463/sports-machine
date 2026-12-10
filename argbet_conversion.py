"""Free-tier Argbet cross-bookmaker conversion adapter.

Accepts an existing booking code from a supported bookmaker and converts it
to another bookmaker. It never places a wager. It checks free quota before the
single billable conversion POST, never retries that POST, and rejects partial
conversions.
"""
import json
import os
import time
import urllib.error
import urllib.request

API_BASE = os.getenv("ARGBET_API_BASE", "https://argbet.co/v1").rstrip("/")
SUPPORTED_PLATFORMS = {
    "sportybet", "melbet", "bet9ja", "onexbet", "onexbet_global",
    "onexbet_ke", "betika", "sportpesa", "betpawa", "msport",
    "betwinner", "megapari", "22bet", "paripesa", "helabet", "ggbet",
}
TIMEOUT = 20


class ArgbetConversionError(RuntimeError):
    pass


def normalize_platform(value):
    key = str(value or "").strip().lower().replace(" ", "").replace("-", "_")
    aliases = {
        "sportybet_ke": "sportybet",
        "sportybet:ke": "sportybet",
        "1xbet": "onexbet",
        "1xbet_ke": "onexbet_ke",
        "1xbet_global": "onexbet_global",
        "betpawa": "betpawa",
    }
    return aliases.get(key, key)


def _request(path, api_key, payload=None):
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Accept": "application/json", "Authorization": "Bearer " + api_key}
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        API_BASE + path, data=body, headers=headers,
        method="GET" if body is None else "POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:300]
        raise ArgbetConversionError(f"Argb​​et API HTTP {error.code}: {detail}".replace("\u200b", "")) from None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        raise ArgbetConversionError(f"Argb​​et API request failed: {type(error).__name__}") from None
    if not isinstance(result, dict) or result.get("success") is not True:
        error = result.get("error") if isinstance(result, dict) else None
        message = error.get("message") if isinstance(error, dict) else None
        raise ArgbetConversionError(str(message or "Argb​​et returned an unsuccessful response.").replace("\u200b", ""))
    return result.get("data") or {}


def convert_source_code(source_code, source_platform, target, expected_legs=None,
                        api_key=None, poll_attempts=5, poll_interval=2):
    """Convert an existing bookmaker code. The source bookmaker is explicit."""
    key = str(api_key or os.getenv("ARGBET_API_KEY", "")).strip()
    if not key:
        raise ArgbetConversionError("ARGBET_API_KEY is not configured.")
    source_platform = normalize_platform(source_platform)
    target = normalize_platform(target)
    source_code = str(source_code or "").strip()
    if not source_code:
        raise ArgbetConversionError("A source booking code is required.")
    if source_platform not in SUPPORTED_PLATFORMS:
        raise ArgbetConversionError("Source bookmaker is not in the supported platform list.")
    if target not in SUPPORTED_PLATFORMS:
        raise ArgbetConversionError("Target bookmaker is not in the supported platform list.")
    if source_platform == target:
        raise ArgbetConversionError("Source and target bookmakers must be different.")
    if expected_legs is not None:
        try:
            expected_legs = int(expected_legs)
        except (TypeError, ValueError):
            raise ArgbetConversionError("Expected selection count is invalid.") from None
        if not 1 <= expected_legs <= 20:
            raise ArgbetConversionError("Expected selection count must be between 1 and 20.")

    quota = _request("/conversions/quota", key)
    day_left = int(quota.get("convert_day_left") or 0)
    month_left = int(quota.get("convert_month_left") or 0)
    if day_left < 1 or month_left < 1:
        raise ArgbetConversionError("Argb​​et free conversion quota is exhausted.".replace("\u200b", ""))

    # Only write/billable call. Do not retry if the response is uncertain.
    job = _request("/conversions", key, {
        "source_platform": source_platform,
        "target_platform": target,
        "betslip_code": source_code,
        "show_live": False,
    })
    job_id = str(job.get("id") or "").strip()
    if not job_id:
        raise ArgbetConversionError("Argb​​et did not return a conversion job ID.")

    result = job
    attempts = max(1, int(poll_attempts))
    for attempt in range(attempts):
        status = str(result.get("status") or "").lower()
        if status not in {"queued", "running"}:
            break
        if attempt + 1 < attempts:
            time.sleep(max(0, float(poll_interval)))
            result = _request("/conversions/" + job_id, key)

    status = str(result.get("status") or "").lower()
    code = str(result.get("target_code") or "").strip()
    kept = result.get("kept") or []
    removed = result.get("removed") or []
    try:
        total_games = int(result.get("total_games") or len(kept))
    except (TypeError, ValueError):
        total_games = -1
    full_slip = (
        status == "ok" and bool(code) and bool(kept) and not removed
        and total_games == len(kept)
        and (expected_legs is None or len(kept) == expected_legs)
    )
    if not full_slip:
        raise ArgbetConversionError(
            f"Conversion to {target} failed full-slip verification "
            f"(status={status or 'unknown'}, kept={len(kept)}, removed={len(removed)}, "
            f"expected={expected_legs if expected_legs is not None else 'all source selections'})."
        )
    return {
        "provider": "Argb​​et Free API".replace("\u200b", ""),
        "source_bookmaker": source_platform,
        "source_code": source_code,
        "bookmaker": target,
        "bookmaker_key": target,
        "code": code,
        "verified": True,
        "selection_count": len(kept),
        "total_odds": result.get("total_odds"),
        "target_url": result.get("target_url"),
        "conversion_job_id": job_id,
    }


def convert_verified_code(source_booking, target, expected_legs, api_key=None,
                          poll_attempts=5, poll_interval=2):
    """Compatibility wrapper for publisher-generated verified source codes."""
    if not isinstance(source_booking, dict) or source_booking.get("verified") is not True:
        raise ArgbetConversionError("Only a verified source booking code can be converted.")
    return convert_source_code(
        source_code=source_booking.get("code"),
        source_platform=source_booking.get("bookmaker_key"),
        target=target,
        expected_legs=expected_legs,
        api_key=api_key,
        poll_attempts=poll_attempts,
        poll_interval=poll_interval,
    )
