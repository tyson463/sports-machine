from booking_provider_readiness import provider_readiness_report


def test_readiness_is_static_and_never_authorizes_booking():
    report = provider_readiness_report(environ={
        "ATTEMPT_BOOKING_CODE": "true",
        "FANSPORT_MBC_API_KEY": "secret",
        "MYBETCODE_API_KEY": "secret",
    }, sports=["football"])

    assert report["external_requests_made"] == 0
    assert report["credits_consumed"] == 0
    assert report["booking_write_authorized"] is False
    assert all(item["booking_write_authorized"] is False for item in report["providers"])
    assert all(item["affordability"] == "not_checked" for item in report["providers"])
    assert all(item["live_health"] == "not_checked" for item in report["providers"])


def test_missing_credentials_and_disabled_gate_are_reported_separately():
    report = provider_readiness_report(environ={
        "ATTEMPT_BOOKING_CODE": "false",
    })
    by_id = {item["provider_id"]: item for item in report["providers"]}

    assert by_id["manage_bet_codes"]["status"] == "credentials_missing"
    assert by_id["mybetcode"]["status"] == "credentials_missing"
    assert by_id["manage_bet_codes"]["write_gate_enabled"] is False


def test_configured_provider_is_only_pending_preflight():
    report = provider_readiness_report(environ={
        "ATTEMPT_BOOKING_CODE": "true",
        "FANSPORT_MBC_API_KEYS": "key-one,key-two",
    }, sports=["tennis"])
    manage = next(
        item for item in report["providers"]
        if item["provider_id"] == "manage_bet_codes"
    )

    assert manage["status"] == "configured_pending_preflight"
    assert manage["supports_requested_sports"] is True
    assert manage["minimum_credits_per_success"] == 2
    assert manage["affordability"] == "not_checked"
    assert manage["booking_write_authorized"] is False


def test_unsupported_sport_does_not_mark_mybetcode_ready():
    report = provider_readiness_report(environ={
        "ATTEMPT_BOOKING_CODE": "true",
        "MYBETCODE_API_KEY": "key",
        "MYBETCODE_LIVE_BOOKING_ENABLED": "true",
    }, sports=["tennis"])
    mybetcode = next(
        item for item in report["providers"]
        if item["provider_id"] == "mybetcode"
    )

    assert mybetcode["status"] == "requested_sport_unsupported"
    assert mybetcode["supports_requested_sports"] is False
    assert mybetcode["booking_write_authorized"] is False



def test_declared_sport_support_does_not_claim_market_or_destination_support():
    report = provider_readiness_report(environ={
        "ATTEMPT_BOOKING_CODE": "true",
        "FANSPORT_MBC_API_KEY": "key",
    }, sports=["football"])
    manage = next(
        item for item in report["providers"]
        if item["provider_id"] == "manage_bet_codes"
    )

    assert manage["supports_requested_sports"] is True
    assert manage["sport_capability_scope"] == "declared_sport_allowlist_only"
    assert manage["market_support"] == "not_checked"
    assert manage["bookmaker_destination_support"] == "not_checked"
    assert manage["fixture_and_selection_mapping"] == "not_checked"
    assert "not checked" in manage["notes"]
