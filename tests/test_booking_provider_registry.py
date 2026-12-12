import booking_provider_registry as registry


def test_fansport_is_not_counted_as_independent_from_manage_bet_codes():
    mbc = registry.get_provider("manage_bet_codes")
    assert mbc.independence_group == "manage_bet_codes"
    assert "FanSport adapter" in mbc.notes


def test_conversion_provider_is_not_a_booking_engine():
    assert registry.get_provider("argbet_melbet_conversion").role == "conversion"
    assert registry.configured_providers(role="booking_engine", environ={
        "ARGBET_CONVERSION_ENABLED": "true", "ARGBET_API_KEY": "secret",
    }) == []


def test_provider_requires_both_explicit_enablement_and_credentials():
    provider = registry.get_provider("mybetcode")
    assert not provider.configured({"MYBETCODE_API_KEY": "secret"})
    assert not provider.configured({"MYBETCODE_ENABLED": "true"})
    assert provider.configured({
        "MYBETCODE_ENABLED": "true", "MYBETCODE_API_KEY": "secret",
    })


def test_sport_capability_filter_is_strict():
    provider = registry.get_provider("mybetcode")
    assert provider.supports(["football", "basketball"])
    assert not provider.supports(["football", "tennis"])


def test_only_booking_engines_are_returned_by_default():
    result = registry.list_providers(role="booking_engine")
    assert all(item["role"] == "booking_engine" for item in result)
    assert len(result) == 4


def test_no_live_providers_are_enabled_by_default():
    assert registry.configured_providers(environ={}) == []
