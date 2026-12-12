import pytest

from booking_provider_interface import (
    AttemptStatus,
    BookingCodeProvider,
    ProviderAttempt,
    publishable_booking,
)


def test_only_verified_code_with_nonempty_share_code_is_publishable():
    result = ProviderAttempt.success(
        "manage_bet_codes",
        {"verified": True, "code": "ABC123", "selection_count": 3},
    )
    assert result.verified is True
    assert result.stop_fallback is False
    assert publishable_booking(result)["code"] == "ABC123"


@pytest.mark.parametrize("booking", [
    {"verified": False, "code": "ABC123"},
    {"verified": True, "code": ""},
    {"verified": True},
])
def test_success_factory_rejects_unverified_or_missing_code(booking):
    with pytest.raises(ValueError):
        ProviderAttempt.success("manage_bet_codes", booking)


def test_ambiguous_write_is_never_retryable_and_stops_fallback():
    result = ProviderAttempt.failure(
        "manage_bet_codes", AttemptStatus.AMBIGUOUS,
        "Write may have succeeded but load-back could not confirm it.",
    )
    assert result.stop_fallback is True
    assert result.retryable is False
    assert publishable_booking(result) is None


def test_ambiguous_write_cannot_be_marked_retryable():
    with pytest.raises(ValueError):
        ProviderAttempt.failure(
            "mybetcode", AttemptStatus.AMBIGUOUS, "Unknown write outcome.",
            retryable=True,
        )


def test_failure_requires_explanation_and_cannot_claim_verified_status():
    with pytest.raises(ValueError):
        ProviderAttempt.failure("mybetcode", AttemptStatus.REJECTED, "")
    with pytest.raises(ValueError):
        ProviderAttempt.failure("mybetcode", AttemptStatus.VERIFIED, "bad")


def test_unavailable_and_unsupported_are_not_publishable():
    for status in (AttemptStatus.UNAVAILABLE, AttemptStatus.UNSUPPORTED):
        result = ProviderAttempt.failure("mybetcode", status, "Not available.")
        assert result.verified is False
        assert publishable_booking(result) is None


def test_protocol_exposes_standard_adapter_method():
    class StubProvider:
        provider_id = "stub"
        display_name = "Stub"

        def create_booking_code(self, slip, credential):
            return ProviderAttempt.failure(
                self.provider_id, AttemptStatus.UNAVAILABLE, "Preflight unavailable."
            )

    assert isinstance(StubProvider(), BookingCodeProvider)
