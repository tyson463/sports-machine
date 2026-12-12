"""Thin common-interface wrappers around the existing booking engines.

The provider-specific adapters remain authoritative for market mapping,
credit checks, destination selection, and load-back verification. These
wrappers normalize outcomes only; they do not add retries or network calls.
"""
from booking_provider_interface import AttemptStatus, ProviderAttempt


class ManageBetCodesProvider:
    provider_id = "manage_bet_codes"
    display_name = "Manage Bet Codes"

    def create_booking_code(self, slip, credential):
        from fansport_booking import (
            FanSportBookingError,
            create_fansport_booking_code,
        )

        try:
            booking = create_fansport_booking_code(slip, credential)
        except FanSportBookingError as error:
            message = str(error)
            lowered = message.casefold()
            if any(marker in lowered for marker in (
                "booking code was not verified by load-back",
                "request failed",
                "http 5", "invalid response", "returned no data object",
            )):
                return ProviderAttempt.failure(
                    self.provider_id, AttemptStatus.AMBIGUOUS, message
                )
            if any(marker in lowered for marker in (
                "http 401", "http 403", "http 429",
                "usable credit(s) remaining",
                "credit balance could not be verified",
                "api key is not configured",
            )):
                return ProviderAttempt.failure(
                    self.provider_id, AttemptStatus.UNAVAILABLE, message
                )
            return ProviderAttempt.failure(
                self.provider_id, AttemptStatus.REJECTED, message
            )
        except Exception as error:
            message = str(error)
            lowered = message.casefold()
            if any(marker in lowered for marker in (
                "http 401", "http 403", "http 429", "usable credit(s) remaining",
                "credit balance could not be verified", "api key is not configured",
            )):
                return ProviderAttempt.failure(
                    self.provider_id, AttemptStatus.UNAVAILABLE, message
                )
            # An unexpected exception may have occurred after the provider
            # accepted the booking POST. Fail closed: never try another engine.
            return ProviderAttempt.failure(
                self.provider_id, AttemptStatus.AMBIGUOUS,
                f"Unexpected Manage Bet Codes outcome; write status is unknown: {message}",
            )
        booking = dict(booking)
        booking["provider"] = self.display_name
        try:
            return ProviderAttempt.success(self.provider_id, booking)
        except (TypeError, ValueError) as error:
            return ProviderAttempt.failure(
                self.provider_id, AttemptStatus.AMBIGUOUS,
                f"Manage Bet Codes returned a result that failed verified-code validation: {error}",
            )


class MyBetCodeProvider:
    provider_id = "mybetcode"
    display_name = "MyBetCode"

    def create_booking_code(self, slip, credential):
        from mybetcode_booking import MyBetCodeError, create_mybetcode_booking_code

        try:
            booking = create_mybetcode_booking_code(slip, credential)
        except MyBetCodeError as error:
            message = str(error)
            lowered = message.casefold()
            if (
                "code failed validity or exact-three-selection verification" in lowered
                or "request failed" in lowered
                or "http 5" in lowered
                or "did not return a booking code" in lowered
                or "returned no data object" in lowered
                or "invalid response" in lowered
            ):
                # A generation request may have reached the provider even when
                # the response/load-back failed. Do not trigger a second engine.
                return ProviderAttempt.failure(
                    self.provider_id, AttemptStatus.AMBIGUOUS, message
                )
            if any(marker in message for marker in (
                "http 401", "http 403", "http 429", "rate limit exceeded",
                "api key is not configured",
            )):
                return ProviderAttempt.failure(
                    self.provider_id, AttemptStatus.UNAVAILABLE, message
                )
            if any(marker in lowered for marker in (
                "does not support", "supports football and basketball",
                "requires exactly three", "cannot map", "missing its line",
            )):
                return ProviderAttempt.failure(
                    self.provider_id, AttemptStatus.UNSUPPORTED, message
                )
            return ProviderAttempt.failure(
                self.provider_id, AttemptStatus.REJECTED, message
            )
        except Exception as error:
            message = str(error)
            lowered = message.casefold()
            if any(marker in lowered for marker in (
                "code failed validity or exact-three-selection verification",
                "request failed", "http 5", "did not return a booking code",
                "returned no data object", "invalid response",
            )):
                return ProviderAttempt.failure(
                    self.provider_id, AttemptStatus.AMBIGUOUS, message
                )
            if any(marker in lowered for marker in (
                "http 401", "http 403", "http 429", "rate limit exceeded",
                "api key is not configured",
            )):
                return ProviderAttempt.failure(
                    self.provider_id, AttemptStatus.UNAVAILABLE, message
                )
            if any(marker in lowered for marker in (
                "does not support", "supports football and basketball",
                "requires exactly three", "cannot map", "missing its line",
            )):
                return ProviderAttempt.failure(
                    self.provider_id, AttemptStatus.UNSUPPORTED, message
                )
            # Unknown exceptions may follow a successful remote write.
            return ProviderAttempt.failure(
                self.provider_id, AttemptStatus.AMBIGUOUS,
                f"Unexpected MyBetCode outcome; write status is unknown: {message}",
            )
        try:
            return ProviderAttempt.success(self.provider_id, booking)
        except (TypeError, ValueError) as error:
            return ProviderAttempt.failure(
                self.provider_id, AttemptStatus.AMBIGUOUS,
                f"MyBetCode returned a result that failed verified-code validation: {error}",
            )
