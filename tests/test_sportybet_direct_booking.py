from datetime import datetime, timedelta, timezone
import sportybet_direct_booking as provider


def _slip():
    kickoff = datetime.now(timezone.utc) + timedelta(hours=4)
    legs = []
    events = []
    for i, (home, away, pick, oid, desc) in enumerate([
        ("Alpha FC", "Beta FC", "Alpha FC", "1", "Home"),
        ("Gamma FC", "Delta FC", "Draw", "2", "Draw"),
        ("Epsilon FC", "Zeta FC", "Zeta FC", "3", "Away"),
    ]):
        event_id = f"sr:match:{i+1}"
        legs.append({
            "event_id": f"internal-{i}", "sport": "football",
            "participant_a": home, "participant_b": away,
            "market": "1x2", "selection": pick,
            "kickoff": (kickoff + timedelta(minutes=i)).isoformat(),
        })
        events.append({
            "eventId": event_id, "homeTeamName": home, "awayTeamName": away,
            "estimateStartTime": int((kickoff + timedelta(minutes=i)).timestamp() * 1000),
            "markets": [{"id": "1", "desc": "1X2", "status": "1", "outcomes": [
                {"id": "1", "desc": "Home", "isActive": True},
                {"id": "2", "desc": "Draw", "isActive": True},
                {"id": "3", "desc": "Away", "isActive": True},
            ]}],
        })
    return {"legs": legs}, events


def test_create_code_calls_book_once_and_loads_back(monkeypatch):
    slip, events = _slip()
    calls = []

    def fake_request(path, *, payload=None, params=None):
        calls.append((path, payload))
        if "factsCenter" in path:
            return {"bizCode": 10000, "data": {"tournaments": [{"events": events}]}}
        if path.endswith("/orders/share"):
            return {"bizCode": 10000, "data": {"shareCode": "SMTEST123"}}
        return {"bizCode": 10000, "data": {"outcomes": [{}, {}, {}], "unavailableOutcomes": []}}

    monkeypatch.setattr(provider, "_request", fake_request)
    result = provider.create_sportybet_booking_code(slip)
    assert result["verified"] is True
    assert result["code"] == "SMTEST123"
    assert len([c for c in calls if c[0].endswith("/orders/share")]) == 1
    assert calls[-1][0].endswith("/orders/share/SMTEST123")


def test_non_1x2_market_rejected_before_network(monkeypatch):
    slip, _ = _slip()
    slip["legs"][0]["market"] = "double chance"
    monkeypatch.setattr(provider, "_request", lambda *a, **k: (_ for _ in ()).throw(AssertionError("network called")))
    try:
        provider.create_sportybet_booking_code(slip)
    except provider.SportyBetBookingError as exc:
        assert "1X2 only" in str(exc)
    else:
        raise AssertionError("unsupported market was accepted")


def test_loadback_requires_three_available_legs(monkeypatch):
    slip, events = _slip()

    def fake_request(path, *, payload=None, params=None):
        if "factsCenter" in path:
            return {"bizCode": 10000, "data": {"tournaments": [{"events": events}]}}
        if path.endswith("/orders/share"):
            return {"bizCode": 10000, "data": {"shareCode": "SMTEST123"}}
        return {"bizCode": 10000, "data": {"outcomes": [{}, {}], "unavailableOutcomes": []}}

    monkeypatch.setattr(provider, "_request", fake_request)
    try:
        provider.create_sportybet_booking_code(slip)
    except provider.SportyBetBookingError as exc:
        assert "load-back" in str(exc)
    else:
        raise AssertionError("incomplete load-back was accepted")
