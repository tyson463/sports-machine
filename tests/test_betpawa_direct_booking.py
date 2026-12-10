import time
from datetime import datetime, timedelta, timezone

import betpawa_direct_booking as adapter


def _future_kickoff():
    return (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()


def _slip():
    kickoff = _future_kickoff()
    return {
        "legs": [
            {"event_id": "fixture-1", "participant_a": "Alpha FC", "participant_b": "Beta FC",
             "kickoff": kickoff, "market": "1x2", "selection": "1", "odds": 1.8},
            {"event_id": "fixture-2", "participant_a": "Gamma FC", "participant_b": "Delta FC",
             "kickoff": kickoff, "market": "1x2", "selection": "2", "odds": 2.0},
            {"event_id": "fixture-3", "participant_a": "Epsilon FC", "participant_b": "Zeta FC",
             "kickoff": kickoff, "market": "1x2", "selection": "draw", "odds": 3.0},
        ]
    }


def test_betpawa_direct_books_and_loadback_verifies_exact_selection_ids(monkeypatch):
    calls = []
    ids = {"Alpha FC": "p1", "Gamma FC": "p2", "Epsilon FC": "p3"}

    def fake_request(method, path, payload=None):
        calls.append((method, path, payload))
        if method == "GET" and path.startswith("v3/search?"):
            term = path.split("=", 1)[1]
            team = next(name for name in ids if name.split()[0].lower() in term.lower())
            return {"events": [{
                "id": "event-" + ids[team],
                "home": team,
                "away": {"Alpha FC": "Beta FC", "Gamma FC": "Delta FC", "Epsilon FC": "Zeta FC"}[team],
                "startTime": int((datetime.now(timezone.utc) + timedelta(days=1)).timestamp() * 1000),
            }]}
        if method == "GET" and path.startswith("v4/events/"):
            event_id = path.rsplit("/", 1)[1]
            return {"markets": [{
                "marketType": {"name": "Match Result"},
                "row": [{"prices": [{
                    "id": ids[{"event-p1": "Alpha FC", "event-p2": "Gamma FC", "event-p3": "Epsilon FC"}[event_id]],
                    "name": {"event-p1": "1", "event-p2": "2", "event-p3": "X"}[event_id],
                    "odds": 1.9,
                }]}],
            }]}
        if method == "POST" and path == "v3/booking-number":
            return {"code": "BP12345"}
        if method == "GET" and path == "v3/booking-number/BP12345":
            return {"items": [{"selections": [{"id": "p1"}, {"id": "p2"}, {"id": "p3"}]}]}
        raise AssertionError((method, path, payload))

    monkeypatch.setattr(adapter, "_request", fake_request)
    result = adapter.create_betpawa_kenya_booking_code(_slip())
    assert result["verified"] is True
    assert result["code"] == "BP12345"
    assert result["selection_count"] == 3
    assert [x[0] for x in calls].count("POST") == 1


def test_betpawa_rejects_loadback_mismatch(monkeypatch):
    def fake_request(method, path, payload=None):
        if method == "GET" and path.startswith("v3/search?"):
            term = path.split("=", 1)[1]
            team = next(name for name in ["Alpha FC", "Gamma FC", "Epsilon FC"] if name.split()[0].lower() in term.lower())
            away = {"Alpha FC": "Beta FC", "Gamma FC": "Delta FC", "Epsilon FC": "Zeta FC"}[team]
            return {"events": [{
                "id": team.split()[0], "home": team, "away": away,
                "startTime": int((datetime.now(timezone.utc) + timedelta(days=1)).timestamp() * 1000),
            }]}
        if method == "GET" and path.startswith("v4/events/"):
            team = path.rsplit("/", 1)[1]
            return {"markets": [{"marketType": {"name": "Match Result"},
                "row": [{"prices": [{"id": "id-" + team, "name": "1", "odds": 2.0}]}]}]}
        if method == "POST":
            return {"code": "BADCODE"}
        if path == "v3/booking-number/BADCODE":
            return {"items": [{"selections": [{"id": "id-Alpha"}]}]}
        raise AssertionError((method, path))

    monkeypatch.setattr(adapter, "_request", fake_request)
    try:
        adapter.create_betpawa_kenya_booking_code(_slip())
    except adapter.BetPawaBookingError as exc:
        assert "load-back verification" in str(exc)
    else:
        raise AssertionError("partial load-back must never be verified")


def test_betpawa_rejects_started_fixtures_before_any_network(monkeypatch):
    slip = _slip()
    slip["legs"][0]["kickoff"] = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    monkeypatch.setattr(adapter, "_request", lambda *a, **k: (_ for _ in ()).throw(AssertionError("network called")))
    try:
        adapter.create_betpawa_kenya_booking_code(slip)
    except adapter.BetPawaBookingError as exc:
        assert "Started fixtures" in str(exc)
    else:
        raise AssertionError("started fixtures must be rejected")
