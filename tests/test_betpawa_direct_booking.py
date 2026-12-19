import datetime
import json
from datetime import timedelta, timezone
from urllib.parse import parse_qs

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
    monkeypatch.setattr(adapter, "_market_rows", lambda _: [{
        "marketType": {"name": "Match Result"},
        "row": [{"prices": [{"id": "price-1", "name": "1", "odds": 1.9}]}],
    }])
    assert adapter._resolve_price(_slip()["legs"][0], {"id": "event-1"}) == {"id": "price-1", "odds": 1.9}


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


def test_readback_verifies_exact_selection_count_and_market_ids():
    payload = {"items": [{"selections": [
        {"market": {"typeId": "3743"}, "selectionInfo": {}},
        {"market": {"typeId": "3743"}, "selectionInfo": {}},
        {"market": {"typeId": "3743"}, "selectionInfo": {}},
    ]}]}
    rows = adapter._readback_rows(payload)
    assert len(rows) == 3
    assert adapter._readback_market_ids(rows) == ["3743", "3743", "3743"]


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


def test_full_betpawa_flow_posts_once_and_verifies_all_three_ids(monkeypatch):
    calls = []
    pairs = [
        ("Alpha FC", "Beta FC", "event-1", "p1", "1"),
        ("Gamma FC", "Delta FC", "event-2", "p2", "2"),
        ("Epsilon FC", "Zeta FC", "event-3", "p3", "X"),
    ]

    def fake_request(method, path, payload=None):
        calls.append((method, path, payload))
        if method == "GET" and path.startswith("v3/search?"):
            term = parse_qs(path.split("?", 1)[1])["name"][0]
            start = _slip()["legs"][0]["kickoff"]
            event = next(({"id": eid, "home": home, "away": away, "startTime": start}
                          for home, away, eid, pid, outcome in pairs
                          if home.split()[0].lower() in term.lower()
                          or away.split()[0].lower() in term.lower()), None)
            return {"events": [event] if event else []}
        if method == "GET" and path.startswith("v4/events/"):
            event_id = path.rsplit("/", 1)[1]
            row = next(row for row in pairs if row[2] == event_id)
            return {"markets": [{"marketType": {"name": "Match Result"},
                                 "row": [{"prices": [{"id": row[3], "name": row[4], "odds": 1.9}]}]}]}
        if method == "POST" and path == "v3/booking-number":
            assert payload["selections"]["selections"][0]["selections"] == ["p1", "p2", "p3"]
            return {"code": "BP12345"}
        if method == "GET" and path == "v3/booking-number/BP12345":
            return {"items": [{"selections": [
                {"market": {"typeId": "3743"}, "selectionInfo": {}},
                {"market": {"typeId": "3743"}, "selectionInfo": {}},
                {"market": {"typeId": "3743"}, "selectionInfo": {}},
            ]}]}
        raise AssertionError((method, path, payload))

    monkeypatch.setattr(adapter, "_request", fake_request)
    result = adapter.create_betpawa_kenya_booking_code(_slip())
    assert result["verified"] is True
    assert result["code"] == "BP12345"
    assert result["selection_count"] == 3
    assert sum(1 for method, path, _ in calls if method == "POST" and path == "v3/booking-number") == 1


def test_betpawa_health_check_uses_read_only_catalogue_and_search(monkeypatch):
    calls = []

    def fake_request(method, path, payload=None):
        calls.append((method, path))
        if path.startswith("v4/categories/list/2"):
            return {"withRegions": [{"id": "football"}]}
        return {"events": []}

    monkeypatch.setattr(adapter, "_request", fake_request)
    result = adapter.health_check()
    assert result["ok"] is True
    assert result["search_api"] == "v3"
    assert calls[0] == ("GET", "v4/categories/list/2?withRegions=true&onlyMeta=false")
    assert calls[1][0] == "GET"
    assert calls[1][1].startswith("v3/search?")


def test_betpawa_team_aliases_normalize_common_fixture_names():
    assert adapter._team_key("Hapoel Be'er Sheva") == adapter._team_key("Hapoel Beer Sheva")
    assert adapter._team_key("Hapoel Be`er Sheva FC") == adapter._team_key("Hapoel Beer Sheva")
    assert adapter._team_key("Juventus Turin") == adapter._team_key("Juventus")
    assert adapter._team_key("SK Sturm Graz") == adapter._team_key("Sturm Graz")
    assert adapter._team_key("Real Betis") == adapter._team_key("Real Betis Seville")
    assert adapter._team_key("Real Racing Club de Santander") == adapter._team_key("Racing Santander")


def test_betpawa_team_aliases_cover_verified_provider_variants():
    pairs = [
        ("Hamburg", "Hamburger SV"),
        ("Schalke", "Schalke 04"),
        ("Schalke", "FC Schalke 04"),
        ("Alaves", "Deportivo Alaves"),
        ("Udinese", "Udinese Calcio"),
        ("Levante", "Levante UD"),
        ("Cagliari", "Cagliari Calcio"),
        ("Augsburg", "FC Augsburg"),
        ("Cologne", "FC Koln"),
        ("Cologne", "1. FC Cologne"),
        ("Betis", "Real Betis Seville"),
        ("Frosinone", "Frosinone Calcio"),
        ("Lazio", "Lazio Rome"),
        ("Lecce", "US Lecce"),
        ("Inter", "Inter Milano"),
        ("Roma", "AS Roma"),
        ("Paderborn", "SC Paderborn 07"),
        ("Elversberg", "SV 07 Elversberg"),
        ("Stuttgart", "VfB Stuttgart"),
        ("Newcastle", "Newcastle United"),
        ("Sassuolo", "Sassuolo Calcio"),
        ("Barcelona", "FC Barcelona"),
        ("Borussia M Gladbach", "Borussia Monchengladbach"),
        ("Bournemouth", "AFC Bournemouth"),
        ("Mainz", "FSV Mainz"),
        ("Parma", "Parma Calcio"),
        ("Brighton", "Brighton & Hove Albion"),
        ("Espanyol", "Espanyol Barcelona"),
        ("Tottenham", "Tottenham Hotspur"),
        ("Real Sociedad", "Real Sociedad San Sebastian"),
        ("Fiorentina", "ACF Fiorentina"),
        ("Monza", "AC Monza"),
        ("Celta", "RC Celta de Vigo"),
        ("Osasuna", "CA Osasuna"),
        ("Freiburg", "SC Freiburg"),
        ("Hoffenheim", "TSG Hoffenheim"),
        ("Genoa", "Genoa CFC"),
        ("Napoli", "SSC Napoli"),
        ("Atalanta", "Atalanta BC"),
    ]
    for provider_name, bookmaker_name in pairs:
        assert adapter._team_key(provider_name) == adapter._team_key(bookmaker_name)


def test_betpawa_maps_core_football_market_to_native_market_id():
    leg = _slip()["legs"][0]
    assert adapter._betpawa_market_id(leg) == "3743"
