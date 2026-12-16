import json
import booking_provider_registry as registry


def test_fansport_is_not_counted_as_independent_from_manage_bet_codes():
    mbc = registry.get_provider("manage_bet_codes")
    assert mbc.independence_group == "manage_bet_codes"
    assert "FanSport adapter" in mbc.notes


def test_conversion_provider_is_not_a_booking_engine():
    assert registry.get_provider("argbet_melbet_conversion").role == "conversion"
    assert registry.configured_providers(role="booking_engine", environ={
        "ATTEMPT_BOOKING_CODE": "true", "ARGBET_API_KEY": "secret",
    }) == []


def test_provider_requires_both_explicit_enablement_and_credentials():
    provider = registry.get_provider("mybetcode")
    assert not provider.configured({"ATTEMPT_BOOKING_CODE": "true", "MYBETCODE_API_KEY": "secret"})
    assert not provider.configured({"MYBETCODE_LIVE_BOOKING_ENABLED": "true"})
    assert provider.configured({
        "MYBETCODE_LIVE_BOOKING_ENABLED": "true", "MYBETCODE_API_KEY": "secret",
    })


def test_existing_plural_key_configuration_is_recognized():
    fansport = registry.get_provider("manage_bet_codes")
    mybetcode = registry.get_provider("mybetcode")
    assert fansport.configured({
        "ATTEMPT_BOOKING_CODE": "true",
        "FANSPORT_MBC_API_KEYS": "key-one,key-two",
    })
    assert not mybetcode.configured({
        "ATTEMPT_BOOKING_CODE": "true", "MYBETCODE_API_KEYS": "key-one,key-two",
    })
    assert mybetcode.configured({
        "MYBETCODE_LIVE_BOOKING_ENABLED": "true", "MYBETCODE_API_KEYS": "key-one,key-two",
    })


def test_sport_capability_filter_is_strict():
    provider = registry.get_provider("mybetcode")
    assert provider.supports(["football", "basketball"])
    assert not provider.supports(["football", "tennis"])


def test_only_booking_engines_are_returned_by_default():
    result = registry.list_providers(role="booking_engine")
    assert all(item["role"] == "booking_engine" for item in result)
    assert len(result) == 2


def test_registry_output_is_json_serializable():
    encoded = json.dumps(registry.list_providers())
    assert '"sports": []' in encoded


def test_conversion_has_no_booking_sport_claims():
    provider = registry.get_provider("argbet_melbet_conversion")
    assert not provider.supports(["football"])


def test_no_live_providers_are_enabled_by_default():
    assert registry.configured_providers(environ={}) == []


def test_unimplemented_direct_adapters_are_planned_not_booking_engines():
    for provider_id in ("betpawa_direct_ke", "sportybet_direct_ke"):
        provider = registry.get_provider(provider_id)
        assert provider.role == "planned"
        assert not provider.sports
