import argbet_conversion as adapter


def _source():
    return {"verified": True, "code": "SB123", "bookmaker_key": "sportybet"}


def test_conversion_checks_free_quota_and_verifies_all_legs(monkeypatch):
    calls = []
    responses = [
        {"convert_day_left": 3, "convert_month_left": 40},
        {"id": "job-1", "status": "queued"},
        {"id": "job-1", "status": "ok", "target_code": "MB123",
         "kept": [{}, {}, {}], "removed": [], "total_games": 3,
         "total_odds": "4.20", "target_url": "https://melbet.com/en/office/share/?code=MB123"},
    ]

    def fake_request(path, key, payload=None):
        calls.append((path, payload))
        return responses.pop(0)

    monkeypatch.setattr(adapter, "_request", fake_request)
    monkeypatch.setattr(adapter.time, "sleep", lambda _: None)
    result = adapter.convert_verified_code(_source(), "melbet", 3, api_key="test")
    assert result["verified"] is True
    assert result["code"] == "MB123"
    assert result["bookmaker"] == "melbet"
    assert [x[0] for x in calls] == ["/conversions/quota", "/conversions", "/conversions/job-1"]


def test_conversion_stops_before_write_when_free_quota_is_empty(monkeypatch):
    calls = []

    def fake_request(path, key, payload=None):
        calls.append(path)
        return {"convert_day_left": 0, "convert_month_left": 10}

    monkeypatch.setattr(adapter, "_request", fake_request)
    try:
        adapter.convert_verified_code(_source(), "melbet", 3, api_key="test")
    except adapter.ArgbetConversionError as error:
        assert "quota is exhausted" in str(error)
    else:
        raise AssertionError("empty free quota must block conversion")
    assert calls == ["/conversions/quota"]


def test_conversion_rejects_partial_or_removed_selections(monkeypatch):
    responses = [
        {"convert_day_left": 1, "convert_month_left": 1},
        {"id": "job-1", "status": "ok", "target_code": "MB123",
         "kept": [{}, {}], "removed": [{}], "total_games": 2},
    ]
    monkeypatch.setattr(adapter, "_request", lambda *a, **k: responses.pop(0))
    try:
        adapter.convert_verified_code(_source(), "melbet", 3, api_key="test")
    except adapter.ArgbetConversionError as error:
        assert "full-slip verification" in str(error)
    else:
        raise AssertionError("partial conversions must not be accepted")


def test_conversion_rejects_unverified_source_before_network(monkeypatch):
    monkeypatch.setattr(adapter, "_request", lambda *a, **k: (_ for _ in ()).throw(AssertionError("network called")))
    try:
        adapter.convert_verified_code(
            {"verified": False, "code": "x", "bookmaker_key": "sportybet"},
            "melbet", 3, api_key="test",
        )
    except adapter.ArgbetConversionError as error:
        assert "verified source" in str(error)
    else:
        raise AssertionError("unverified source code was accepted")


def test_melbet_source_can_convert_to_sportybet_with_all_legs_kept(monkeypatch):
    responses = [
        {"convert_day_left": 2, "convert_month_left": 20},
        {"id": "job-2", "status": "ok", "target_code": "SB456",
         "kept": [{}, {}, {}], "removed": [], "total_games": 3},
    ]
    monkeypatch.setattr(adapter, "_request", lambda *a, **k: responses.pop(0))
    result = adapter.convert_source_code("MB123", "melbet", "sportybet", api_key="test")
    assert result["source_bookmaker"] == "melbet"
    assert result["bookmaker"] == "sportybet"
    assert result["code"] == "SB456"
    assert result["selection_count"] == 3
