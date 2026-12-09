import pytest
import mybetcode_booking as adapter
from mybetcode_booking import MyBetCodeError


def leg(home="Arsenal", away="Chelsea", market="1x2", selection="Arsenal"):
    return {
        "sport_name": "Football", "participant_a": home, "participant_b": away,
        "market": market, "selection": selection, "odds": 1.9,
        "kickoff": "2026-12-10T15:00:00Z", "competition": "Premier League",
    }


def test_maps_three_leg_football_slip_to_mybetcode_payload():
    slip = {"legs": [leg(), {**leg("Liverpool", "Everton", "totals", "Over"), "point": 2.5}, leg("Roma", "Lazio", "both teams to score", "Yes")]}
    assert adapter._selection(slip["legs"][0])["market"] == "_1x2"
    assert adapter._selection(slip["legs"][1])["specifier"] == "2.5"
    assert adapter._selection(slip["legs"][2])["pick"] == "yes"


def test_totals_requires_line():
    item = leg(market="totals", selection="Under")
    with pytest.raises(MyBetCodeError, match="missing its line"):
        adapter._selection(item)


def test_rejects_non_football_leg():
    item = leg()
    item["sport_name"] = "Basketball"
    with pytest.raises(MyBetCodeError, match="football legs only"):
        adapter._selection(item)


def test_requires_exactly_three_legs():
    with pytest.raises(MyBetCodeError, match="exactly three"):
        adapter.create_mybetcode_booking_code({"legs": [leg()]}, "test-key")


def test_generates_then_loads_back_and_verifies_code(monkeypatch):
    calls = []
    def fake_request(path, api_key, payload=None, params=None, timeout=25):
        calls.append((path, payload, params))
        if path == "/generate":
            return {"share_code": "ABC123"}
        return {"valid": True, "selection_count": 3, "total_odds": 6.2}
    monkeypatch.setattr(adapter, "_request", fake_request)
    slip = {"legs": [leg(), leg("Liverpool", "Everton", selection="Liverpool"), leg("Roma", "Lazio", selection="Roma")]}
    result = adapter.create_mybetcode_booking_code(slip, "secret", bookmakers=["sportybet:ke"])
    assert result["verified"] is True
    assert result["code"] == "ABC123"
    assert result["bookmaker"] == "sportybet:ke"
    assert [call[0] for call in calls] == ["/generate", "/lookup"]
    assert calls[0][1]["skip_unresolved"] is False


def test_falls_back_to_next_bookmaker_after_first_fails(monkeypatch):
    attempts = []
    def fake_request(path, api_key, payload=None, params=None, timeout=25):
        if path == "/generate":
            bookie = payload["bookie"]
            attempts.append(bookie)
            if bookie == "sportybet:ke":
                raise MyBetCodeError("destination unavailable")
            return {"share_code": "XYZ789"}
        return {"valid": True, "selection_count": 3}
    monkeypatch.setattr(adapter, "_request", fake_request)
    slip = {"legs": [leg(), leg("Liverpool", "Everton", selection="Liverpool"), leg("Roma", "Lazio", selection="Roma")]}
    result = adapter.create_mybetcode_booking_code(
        slip, "secret", bookmakers=["sportybet:ke", "bangbet"]
    )
    assert result["bookmaker"] == "bangbet"
    assert attempts == ["sportybet:ke", "bangbet"]


def test_rejects_code_that_does_not_load_back_as_three_legs(monkeypatch):
    def fake_request(path, api_key, payload=None, params=None, timeout=25):
        return {"share_code": "BAD123"} if path == "/generate" else {"valid": True, "selection_count": 2}
    monkeypatch.setattr(adapter, "_request", fake_request)
    slip = {"legs": [leg(), leg("Liverpool", "Everton", selection="Liverpool"), leg("Roma", "Lazio", selection="Roma")]}
    with pytest.raises(MyBetCodeError, match="No MyBetCode destination"):
        adapter.create_mybetcode_booking_code(slip, "secret", bookmakers=["sportybet:ke"])


def test_stops_destination_rotation_after_provider_rate_limit(monkeypatch):
    attempts = []
    def fake_request(path, api_key, payload=None, params=None, timeout=25):
        if path == "/generate":
            attempts.append(payload["bookie"])
            raise MyBetCodeError("MyBetCode rejected /generate (HTTP 429): Rate limit exceeded.")
        raise AssertionError("lookup must not run after a failed generate")
    monkeypatch.setattr(adapter, "_request", fake_request)
    slip = {"legs": [leg(), leg("Liverpool", "Everton", selection="Liverpool"), leg("Roma", "Lazio", selection="Roma")]}
    with pytest.raises(MyBetCodeError, match="No MyBetCode destination"):
        adapter.create_mybetcode_booking_code(slip, "secret", bookmakers=["sportybet:ke", "bangbet"])
    assert attempts == ["sportybet:ke"]
