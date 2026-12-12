import pytest

from booking_provider_interface import AttemptStatus
from booking_provider_adapters import ManageBetCodesProvider, MyBetCodeProvider


def test_manage_bet_codes_wrapper_returns_verified_provider_attempt(monkeypatch):
    import fansport_booking

    monkeypatch.setattr(
        fansport_booking, "create_fansport_booking_code",
        lambda slip, key: {"verified": True, "code": "FAN123", "bookmaker": "FanSport"},
    )
    result = ManageBetCodesProvider().create_booking_code({"legs": []}, "secret")
    assert result.verified is True
    assert result.provider_id == "manage_bet_codes"
    assert result.booking["provider"] == "Manage Bet Codes"


def test_manage_bet_codes_loadback_failure_is_ambiguous(monkeypatch):
    import fansport_booking

    def fail(*args):
        raise fansport_booking.FanSportBookingError(
            "FanSport booking code was not verified by load-back."
        )

    monkeypatch.setattr(fansport_booking, "create_fansport_booking_code", fail)
    result = ManageBetCodesProvider().create_booking_code({"legs": []}, "secret")
    assert result.status is AttemptStatus.AMBIGUOUS
    assert result.stop_fallback is True


def test_manage_bet_codes_credit_shortage_is_unavailable(monkeypatch):
    import fansport_booking

    def fail(*args):
        raise fansport_booking.FanSportBookingError(
            "Manage Bet Codes has 1 usable credit(s) remaining."
        )

    monkeypatch.setattr(fansport_booking, "create_fansport_booking_code", fail)
    result = ManageBetCodesProvider().create_booking_code({"legs": []}, "secret")
    assert result.status is AttemptStatus.UNAVAILABLE
    assert result.stop_fallback is False


def test_mybetcode_wrapper_returns_verified_provider_attempt(monkeypatch):
    import mybetcode_booking

    monkeypatch.setattr(
        mybetcode_booking, "create_mybetcode_booking_code",
        lambda slip, key: {"verified": True, "code": "MYB123"},
    )
    result = MyBetCodeProvider().create_booking_code({"legs": []}, "secret")
    assert result.verified is True
    assert result.booking["code"] == "MYB123"


def test_mybetcode_loadback_failure_stops_fallback(monkeypatch):
    import mybetcode_booking

    def fail(*args):
        raise mybetcode_booking.MyBetCodeError(
            "No MyBetCode destination produced a verified code. "
            "sportybet:ke: Code failed validity or exact-three-selection verification."
        )

    monkeypatch.setattr(mybetcode_booking, "create_mybetcode_booking_code", fail)
    result = MyBetCodeProvider().create_booking_code({"legs": []}, "secret")
    assert result.status is AttemptStatus.AMBIGUOUS
    assert result.stop_fallback is True


def test_mybetcode_network_failure_is_conservatively_ambiguous(monkeypatch):
    import mybetcode_booking

    def fail(*args):
        raise mybetcode_booking.MyBetCodeError(
            "MyBetCode request failed: connection reset"
        )

    monkeypatch.setattr(mybetcode_booking, "create_mybetcode_booking_code", fail)
    result = MyBetCodeProvider().create_booking_code({"legs": []}, "secret")
    assert result.status is AttemptStatus.AMBIGUOUS
    assert result.stop_fallback is True


def test_mybetcode_unsupported_sport_is_not_ambiguous(monkeypatch):
    import mybetcode_booking

    def fail(*args):
        raise mybetcode_booking.MyBetCodeError(
            "MyBetCode fallback currently supports football and basketball legs only."
        )

    monkeypatch.setattr(mybetcode_booking, "create_mybetcode_booking_code", fail)
    result = MyBetCodeProvider().create_booking_code({"legs": []}, "secret")
    assert result.status is AttemptStatus.UNSUPPORTED
    assert result.stop_fallback is False


def test_manage_bet_codes_transport_failure_is_ambiguous(monkeypatch):
    import fansport_booking

    def fail(*args):
        raise fansport_booking.FanSportBookingError(
            "Manage Bet Codes API request failed: connection reset"
        )

    monkeypatch.setattr(fansport_booking, "create_fansport_booking_code", fail)
    result = ManageBetCodesProvider().create_booking_code({"legs": []}, "secret")
    assert result.status is AttemptStatus.AMBIGUOUS
    assert result.stop_fallback is True


def test_manage_bet_codes_unexpected_exception_is_ambiguous(monkeypatch):
    import fansport_booking

    def fail(*args):
        raise RuntimeError("unexpected transport-layer failure")

    monkeypatch.setattr(fansport_booking, "create_fansport_booking_code", fail)
    result = ManageBetCodesProvider().create_booking_code({"legs": []}, "secret")
    assert result.status is AttemptStatus.AMBIGUOUS
    assert result.stop_fallback is True


def test_mybetcode_unexpected_exception_is_ambiguous(monkeypatch):
    import mybetcode_booking

    def fail(*args):
        raise RuntimeError("unexpected transport-layer failure")

    monkeypatch.setattr(mybetcode_booking, "create_mybetcode_booking_code", fail)
    result = MyBetCodeProvider().create_booking_code({"legs": []}, "secret")
    assert result.status is AttemptStatus.AMBIGUOUS
    assert result.stop_fallback is True


def test_mybetcode_unsupported_market_remains_unsupported(monkeypatch):
    import mybetcode_booking

    def fail(*args):
        raise mybetcode_booking.MyBetCodeError(
            "MyBetCode does not support market 'cards'."
        )

    monkeypatch.setattr(mybetcode_booking, "create_mybetcode_booking_code", fail)
    result = MyBetCodeProvider().create_booking_code({"legs": []}, "secret")
    assert result.status is AttemptStatus.UNSUPPORTED
    assert result.stop_fallback is False
