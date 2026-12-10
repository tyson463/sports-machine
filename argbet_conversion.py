"""Free-tier Argbet cross-bookmaker conversion adapter.

Converts an already verified source booking code. It never places a wager.
It checks free quota before the single billable conversion POST and rejects
partial conversions. The POST is never automatically retried.
"""
import json
import os
import time
import urllib.error
import urllib.request

API_BASE = os.getenv("ARGBET_API_BASE", "https://argbet.co/v1").rstrip("/")
ALLOWED_TARGETS = {
    "melbet", "sportybet", "bet9ja", "onexbet", "onexbet_global",
    "onexbet_ke", "betika", "sportpesa", "betpawa", "msport",
    "betwinner", "megapari", "22bet", "paripesa", "helabet",
}
TIMEOUT = 20


class ArgbetConversionError(RuntimeError):
    pass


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
        raise ArgbetConversionError(
            f"Argb​​et API HTTP {error.code}: {detail}".replace("\u200b", "")
        ) from None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        raise ArgbetConversionError(
            f"Argb​​et API request failed: {type(error).__name__}".replace("\u200b", "")
        ) from None
    if not isinstance(result, dict) or result.get("success") is not True:
        error = result.get("error") if isinstance(result, dict) else None
        message = error.get("message") if isinstance(error, dict) else None
        raise ArgbetConversionError(str(message or "Argb​​et returned an unsuccessful response.").replace("\u200b", ""))
    return result.get("data") or {}


def convert_verified_code(source_booking, target, expected_legs, api_key=None,
                          poll_attempts=5, poll_interval=2):
    """Convert a verified source code once; check free quota and load-back result."""
    key = str(api_key or os.getenv("ARGBET_API_KEY", "")).strip()
    if not key:
        raise ArgbetConversionError("ARGBET_API_KEY is not configured.")
    if not isinstance(source_booking, dict) or source_booking.get("verified") is not True:
        raise ArgbetConversionError("Only a verified source booking code can be converted.")
    source_code = str(source_booking.get("code") or "").strip()
    source_platform = str(source_booking.get("bookmaker_key") or "").strip().lower()
    if not source_code or not source_platform:
        raise ArgbetConversionError("Source booking code and bookmaker key are required.")
    if source_platform != "sportybet":
        raise ArgbetConversionError("Free Melbet conversion is currently enabled only from verified SportyBet source codes.")
    target = str(target or "").strip().lower()
    if target not in ALLOWED_TARGETS:
        raise ArgbetConversionError("Target bookmaker is not in the allowlist.")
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

    # The only write/billable call. Do not retry it if the response is uncertain.
    job = _request("/conversions", key, {
        "source_platform": source_platform,
        "target_platform": target,
        "betslip_code": source_code,
        "show_live": False,
    })
    job_id = str(job.get("id") or "").strip()
    if not job_id:
        raise ArgbetConversionError("Argb​​et did not return a conversion job ID.".replace("\u200b", ""))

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
    if status != "ok" or not code or removed or len(kept) != expected_legs or total_games != expected_legs:
        raise ArgbetConversionError(
            f"Conversion to {target} failed full-slip verification "
            f"(status={status or 'unknown'}, kept={len(kept)}, removed={len(removed)}, expected={expected_legs})."
        )
    return {
        "provider": "Argb​​et Free API".replace("\u200b", ""),
        "bookmaker": target,
        "bookmaker_key": target,
        "code": code,
        "verified": True,
        "selection_count": expected_legs,
        "total_odds": result.get("total_odds"),
        "target_url": result.get("target_url"),
        "source_bookmaker": source_platform,
        "source_code": source_code,
        "conversion_job_id": job_id,
    }
