import datetime
from datetime import timedelta, timezone

import betpawa_direct_booking as adapter


def _future():
    return (datetime.datetime.now(timezone.utc) + timedelta(days=1)).isoformat()


def _slip():
    kickoff = _future()
    return {"legs": [
        {"event_id": "1", "participant_a": "Alpha FC", "participant_b": "Beta FC", "kickoff": kickoff, "market": "1x2", "selection": "1", "odds": 1.8},
        {"event_id": "2", "participant_a": "Gamma FC", "participant_b": "Delta FC", "kickoff": kickoff, "market": "1x2", "selection": "2", "odds": 2.0},
        {"event_id": "3", "participant_a": "Epsilon FC", "participant_b": "Zeta FC", "kickoff": kickoff, "market": "1x2", "selection": "draw", "odds": 3.0},
    ]}


def test_market_resolver_requires_one_exact_market_outcome(monkeypatch):
    event = {"id": "event-1"}
    monkeypatch.setattr(adapter, "_market_rows", lambda _: [{
        "marketType": {"name": "Match Result"},
        "row": [{"prices": [{"id": "price-1", "name": "1", "odds": 1.9}]}],
    }])
    result = adapter._resolve_price(_slip()["legs"][0], event)
    assert result == {"id": "price-1", "odds": 1.9}


def test_market_resolver_rejects_ambiguous_duplicate_outcomes(monkeypatch):
    monkeypatch.setattr(adapter, "_market_rows", lambda _: [{
        "marketType": {"name": "Match Result"},
        "row": [{"prices": [
            {"id": "price-1", "name": "1", "odds": 1.9},
            {"id": "price-2", "name": "Home", "odds": 1.8},
        ]}],
    }])
    try:
        adapter._resolve_price(_slip()["legs"][0], {"id": "event-1"})
    except adapter.BetPawaBookingError as exc:
        assert "missing or ambiguous" in str(exc)
    else:
        raise AssertionError("ambiguous outcome must be rejected")


def test_readback_ids_extracts_only_returned_selection_identifiers():
    payload = {"items": [{"selections": [{"id": "p1"}, {"priceId": "p2"}, "p3"]}]}
    assert adapter._readback_ids(payload) == ["p1", "p2", "p3"]


def test_betpawa_rejects_started_fixtures_before_any_network(monkeypatch):
    slip = _slip()
    slip["legs"][0]["kickoff"] = (datetime.datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    monkeypatch.setattr(adapter, "_request", lambda *a, **k: (_ for _ in ()).throw(AssertionError("network called")))
    try:
        adapter.create_betpawa_kenya_booking_code(slip)
    except adapter.BetPawaBookingError as exc:
        assert "Started fixtures" in str(exc)
    else:
        raise AssertionError("started fixtures must be rejected")
