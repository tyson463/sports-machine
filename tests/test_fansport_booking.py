import pytest
import fansport_booking as fb


def sample_slip():
    return {"legs": [
        {"participant_a": "Arsenal", "participant_b": "Chelsea", "market": "totals",
         "selection": "Over", "point": 2.5, "odds": 1.8, "kickoff": "2026-12-10T19:00:00Z"},
        {"participant_a": "Lakers", "participant_b": "Celtics", "market": "moneyline",
         "selection": "Lakers", "point": None, "odds": 1.9, "kickoff": "2026-12-10T20:00:00Z"},
        {"participant_a": "Rangers", "participant_b": "Bruins", "market": "moneyline",
         "selection": "Draw", "point": None, "odds": 2.1, "kickoff": "2026-12-10T21:00:00Z"},
    ]}


def test_market_matching_uses_market_outcome_and_line():
    event = {"markets": [
        {"canonical_market": "Over/Under", "line": "2.5", "outcomes": [
            {"canonical_outcome": "over", "key": "k1", "odds": "1.8", "available": True}
        ]}
    ]}
    pick = fb._find_market(sample_slip()["legs"][0], {
        "event_id": "event-1", "home": "Arsenal", "away": "Chelsea", **event
    })
    assert pick["key"] == "k1"
    assert pick["odds"] == "1.8"


def test_market_matching_rejects_wrong_line():
    event = {"markets": [
        {"canonical_market": "Over/Under", "line": "3.5", "outcomes": [
            {"canonical_outcome": "over", "key": "k1", "odds": "1.8", "available": True}
        ]}
    ]}
    with pytest.raises(fb.FanSportBookingError, match="market/selection"):
        fb._find_market(sample_slip()["legs"][0], {
            "event_id": "event-1", "home": "Arsenal", "away": "Chelsea", **event
        })


def test_code_flow_searches_resolves_books_and_verifies(monkeypatch):
    calls = []
    def fake_request(path, key, payload=None, timeout=25):
        calls.append((path, payload))
        if path == "/events/search":
            events = []
            for i, leg in enumerate(sample_slip()["legs"], 1):
                market = "Over/Under" if leg["market"] == "totals" else "Moneyline"
                outcome = "over" if leg["selection"] == "Over" else (
                    "home" if leg["selection"] == "Lakers" else "draw"
                )
                events.append({"events": [{
                    "event_id": f"e{i}", "home": leg["participant_a"], "away": leg["participant_b"],
                    "confidence": "exact", "bookable": True,
                    "markets": [{"canonical_market": market, "line": "2.5" if i == 1 else None,
                        "outcomes": [{"canonical_outcome": outcome, "key": f"k{i}",
                                      "odds": str(leg["odds"]), "available": True}]}]
                }]})
            return {"results": events}
        if path == "/resolve":
            return {"status": "ready", "plan_id": "plan_123", "summary": {"resolved": 3}}
        if path == "/book":
            return {"success": True, "verified": True, "code": "A1B2C", "total_odds": "7.18"}
        raise AssertionError(path)
    monkeypatch.setattr(fb, "_request", fake_request)
    result = fb.create_fansport_booking_code(sample_slip(), "test-key")
    assert result["code"] == "A1B2C"
    assert result["verified"] is True
    assert [call[0] for call in calls] == ["/events/search", "/resolve", "/book"]
    assert calls[1][1]["strict"] is True
    assert calls[2][1]["accept_odds_change"] is False


def test_missing_api_key_fails_closed():
    with pytest.raises(fb.FanSportBookingError, match="not configured"):
        fb.create_fansport_booking_code(sample_slip(), "")


def test_handicap_selection_label_resolves_plain_team_outcome():
    leg = {
        "participant_a": "Al-Faisaly FC",
        "participant_b": "Al-Khaleej Club",
        "market": "asian_handicap",
        "selection": "Al-Khaleej Club (+1.5)",
        "point": -1.5,
    }
    assert fb._desired_outcome(leg) == "away"


def test_handicap_market_matching_preserves_exact_line_and_away_side():
    leg = {
        "participant_a": "Al-Faisaly FC",
        "participant_b": "Al-Khaleej Club",
        "market": "asian_handicap",
        "selection": "Al-Khaleej Club (+1.5)",
        "point": -1.5,
        "odds": 1.205,
    }
    event = {
        "event_id": "event-handicap",
        "home": "Al-Faisaly FC",
        "away": "Al-Khaleej Club",
        "markets": [{
            "canonical_market": "Asian Handicap",
            "line": "-1.5",
            "outcomes": [{
                "canonical_outcome": "away",
                "key": "away-plus-1-5",
                "odds": "1.205",
                "available": True,
            }],
        }],
    }
    assert fb._find_market(leg, event)["key"] == "away-plus-1-5"
