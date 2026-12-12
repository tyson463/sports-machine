"""Shared, side-effect-aware contract for booking-code provider adapters.

This module intentionally contains no network calls and performs no booking.
Adapters must preserve provider-specific preflight and load-back verification,
then translate their result into ProviderAttempt for orchestration.
"""
from dataclasses import dataclass
from enum import Enum
from typing import Mapping, Optional, Protocol, runtime_checkable


class AttemptStatus(str, Enum):
    VERIFIED = "verified"
    UNAVAILABLE = "unavailable"
    REJECTED = "rejected"
    AMBIGUOUS = "ambiguous"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class ProviderAttempt:
    """Normalized result; only VERIFIED may be published or cached as a code."""

    provider_id: str
    status: AttemptStatus
    booking: Optional[Mapping[str, object]] = None
    error: Optional[str] = None
    retryable: bool = False

    @property
    def verified(self) -> bool:
        return (
            self.status is AttemptStatus.VERIFIED
            and isinstance(self.booking, Mapping)
            and self.booking.get("verified") is True
            and bool(str(self.booking.get("code") or "").strip())
        )

    @property
    def stop_fallback(self) -> bool:
        """An ambiguous write must never trigger another provider write."""
        return self.status is AttemptStatus.AMBIGUOUS

    @classmethod
    def success(cls, provider_id: str, booking: Mapping[str, object]):
        if not isinstance(booking, Mapping):
            raise TypeError("A verified provider result must be a mapping.")
        if booking.get("verified") is not True or not str(booking.get("code") or "").strip():
            raise ValueError("A provider result is not verified or has no share code.")
        return cls(provider_id=provider_id, status=AttemptStatus.VERIFIED,
                   booking=dict(booking))

    @classmethod
    def failure(cls, provider_id: str, status: AttemptStatus, error: str,
                *, retryable: bool = False):
        if status is AttemptStatus.VERIFIED:
            raise ValueError("Use success() for verified booking results.")
        if not str(error or "").strip():
            raise ValueError("A failed provider attempt must explain the outcome.")
        if status is AttemptStatus.AMBIGUOUS and retryable:
            raise ValueError("Ambiguous writes are never automatically retryable.")
        return cls(provider_id=provider_id, status=status,
                   error=str(error), retryable=bool(retryable))


@runtime_checkable
class BookingCodeProvider(Protocol):
    """Common adapter surface; implementations retain their own safety checks."""

    provider_id: str
    display_name: str

    def create_booking_code(self, slip: Mapping[str, object],
                            credential: str) -> ProviderAttempt:
        """Create and independently load-back verify a share code; never place a bet."""
        ...


def publishable_booking(attempt: ProviderAttempt) -> Optional[Mapping[str, object]]:
    """Return a booking payload only when the normalized result is fully verified."""
    return attempt.booking if isinstance(attempt, ProviderAttempt) and attempt.verified else None
