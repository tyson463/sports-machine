"""Static, read-only readiness report for booking-code providers.

This module deliberately makes no provider requests. It reports local
configuration and declared capabilities only; live health, quota, and
affordability remain unknown until a separately authorised preflight.
"""
import os

from booking_provider_registry import PROVIDERS


def provider_readiness_report(environ=None, sports=None):
    env = os.environ if environ is None else environ
    requested_sports = tuple(
        str(sport).strip().lower()
        for sport in (sports or ())
        if str(sport).strip()
    )
    providers = []

    for spec in PROVIDERS:
        if spec.role != "booking_engine":
            continue

        credentials_present = any(
            part.strip()
            for variable in spec.env_credentials
            for part in str(env.get(variable, "")).split(",")
        )
        write_gate_enabled = (
            str(env.get(spec.env_enabled, "false")).strip().lower() == "true"
        )
        supported = (
            spec.supports(requested_sports)
            if requested_sports
            else True
        )

        if not credentials_present:
            status = "credentials_missing"
        elif not write_gate_enabled:
            status = "write_gate_disabled"
        elif not supported:
            status = "requested_sport_unsupported"
        else:
            status = "configured_pending_preflight"

        providers.append({
            "provider_id": spec.provider_id,
            "display_name": spec.display_name,
            "status": status,
            "credentials_present": credentials_present,
            "write_gate_enabled": write_gate_enabled,
            "supports_requested_sports": supported,
            "sport_capability_scope": "declared_sport_allowlist_only",
            "market_support": "not_checked",
            "bookmaker_destination_support": "not_checked",
            "fixture_and_selection_mapping": "not_checked",
            "supported_sports": sorted(spec.sports),
            "requested_sports": list(requested_sports),
            "affordability": "not_checked",
            "live_health": "not_checked",
            "booking_write_authorized": False,
            "notes": (
                "Static configuration and declared sport allowlist only; market, "
                "bookmaker destination, fixture and selection compatibility "
                "are not checked. No provider API was contacted. A separate "
                "authorised preflight is required before any write."
            ),
            "minimum_credits_per_success": (
                2 if spec.provider_id == "manage_bet_codes" else None
            ),
        })

    return {
        "status": "read_only_report",
        "provider_count": len(providers),
        "requested_sports": list(requested_sports),
        "external_requests_made": 0,
        "credits_consumed": 0,
        "booking_write_authorized": False,
        "providers": providers,
    }
