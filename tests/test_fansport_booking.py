import pytest
import fansport_booking as fb


def sample_slip():
    return {"legs": [
        {"sport": "football", "participant_a": "Arsenal", "participant_b": "Chelsea", "market": "totals",
         "selection": "Over", "point": 2.5, "odds": 1.8, "kickoff": "2026-12-10T19:00:00Z"},
        {"sport": "basketball", "participant_a": "Lakers", "participant_b": "Celtics", "market": "moneyline",
         "selection": "Lakers", "point": None, "odds": 1.9, "kickoff": "2026-12-10T20:00:00Z"},
        {"sport": "ice_hockey", "participant_a": "Rangers", "participant_b": "Bruins", "market": "moneyline",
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
        if path.startswith("/usage"):
            return {"regular_credits": {"remaining": 5}, "api_credits": {"total_remaining": 0}}
        if path == "/bookmakers":
            return {"bookmakers": [
                {"key": "fansport", "name": "FanSport", "countries": ["KE"], "supports_book": True, "supports_search": True, "supports_markets": True, "supports_resolve": True},
                {"key": "sportybet_ke", "name": "SportyBet Kenya", "countries": ["KE"], "supports_book": True, "supports_search": True, "supports_markets": True, "supports_resolve": True},
            ]}
        calls.append((path, payload))
        if path == "/events/search":
            results = []
            for query in payload["queries"]:
                leg = next(
                    item for item in sample_slip()["legs"]
                    if query["q"] == item["participant_a"] + " vs " + item["participant_b"]
                )
                index = sample_slip()["legs"].index(leg) + 1
                market = "Over/Under" if leg["market"] == "totals" else "Moneyline"
                outcome = "over" if leg["selection"] == "Over" else (
                    "home" if leg["selection"] == "Lakers" else "draw"
                )
                results.append({"events": [{
                    "event_id": f"e{index}", "home": leg["participant_a"], "away": leg["participant_b"],
                    "confidence": "exact", "bookable": True,
                    "markets": [{"canonical_market": market, "line": "2.5" if index == 1 else None,
                        "outcomes": [{"canonical_outcome": outcome, "key": f"k{index}",
                                      "odds": str(leg["odds"]), "available": True}]}]
                }]})
            return {"results": results}
        if path == "/resolve":
            return {"status": "ready", "plan_id": "plan_123", "summary": {"resolved": 3}}
        if path == "/book":
            return {"success": True, "verified": True, "code": "A1B2C", "total_odds": "7.18"}
        raise AssertionError(path)
    monkeypatch.setattr(fb, "_request", fake_request)
    result = fb.create_fansport_booking_code(sample_slip(), "test-key")
    assert result["code"] == "A1B2C"
    assert result["verified"] is True
    search_calls = [payload for path, payload in calls if path == "/events/search"]
    assert [payload["sport"] for payload in search_calls] == [
        "football", "basketball", "ice_hockey"
    ]
    assert [call[0] for call in calls] == [
        "/events/search", "/events/search", "/events/search", "/resolve", "/book"
    ]
    assert calls[-2][1]["strict"] is True
    assert calls[-1][1]["accept_odds_change"] is False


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


def test_team_key_ignores_common_club_suffixes_only():
    assert fb._team_key("Al-Faisaly FC") == fb._team_key("Al Faisaly")
    assert fb._team_key("Al-Khaleej Club") == fb._team_key("Al Khaleej")
    assert fb._team_key("Manchester United") != fb._team_key("Manchester City")


def test_exact_fixture_match_accepts_common_club_suffix_differences(monkeypatch):
    slip = {"legs": [
        {"participant_a": "Al-Faisaly FC", "participant_b": "Al-Khaleej Club",
         "market": "totals", "selection": "Under", "point": 3.5,
         "odds": 1.4, "kickoff": "2026-12-10T14:45:00Z"},
        {"participant_a": "Diriyah Club", "participant_b": "Al-Fayha FC",
         "market": "totals", "selection": "Over", "point": 0.5,
         "odds": 1.3, "kickoff": "2026-12-10T17:30:00Z"},
        {"participant_a": "Abha Club", "participant_b": "Al-Riyadh SC",
         "market": "totals", "selection": "Under", "point": 3.5,
         "odds": 1.5, "kickoff": "2026-12-10T12:30:00Z"},
    ]}
    def fake_request(path, key, payload=None, timeout=25):
        if path.startswith("/usage"):
            return {"regular_credits": {"remaining": 5}, "api_credits": {"total_remaining": 0}}
        if path == "/bookmakers":
            return {"bookmakers": [
                {"key": "fansport", "name": "FanSport", "countries": ["KE"], "supports_book": True, "supports_search": True, "supports_markets": True, "supports_resolve": True},
                {"key": "sportybet_ke", "name": "SportyBet Kenya", "countries": ["KE"], "supports_book": True, "supports_search": True, "supports_markets": True, "supports_resolve": True},
            ]}
        if path == "/events/search":
            names = [
                ("Al Faisaly", "Al Khaleej"),
                ("Diriyah", "Al Fayha"),
                ("Abha", "Al Riyadh"),
            ]
            return {"results": [
                {"events": [{
                    "event_id": f"e{i}", "home": home, "away": away,
                    "confidence": "exact", "bookable": True,
                    "markets": [{
                        "canonical_market": "Over/Under", "line": str(slip["legs"][i-1]["point"]),
                        "outcomes": [{"canonical_outcome": "under" if slip["legs"][i-1]["selection"] == "Under" else "over",
                                      "key": f"k{i}", "odds": str(slip["legs"][i-1]["odds"]),
                                      "available": True}],
                    }],
                }]}
                for i, (home, away) in enumerate(names, 1)
            ]}
        if path == "/resolve":
            return {"status": "ready", "plan_id": "p", "summary": {"resolved": 3}}
        if path == "/book":
            return {"success": True, "verified": True, "code": "XYZ123"}
        raise AssertionError(path)
    monkeypatch.setattr(fb, "_request", fake_request)
    result = fb.create_fansport_booking_code(slip, "test-key")
    assert result["verified"] is True
    assert result["code"] == "XYZ123"


def test_team_key_maps_al_faisaly_harmah_to_al_faisaly():
    assert fb._team_key("Al-Faisaly Harmah") == fb._team_key("Al-Faisaly FC")


def test_team_key_normalizes_verified_european_club_display_names():
    assert fb._team_key("Hapoel Be`er Sheva FC") == fb._team_key("Hapoel Be'er Sheva")
    assert fb._team_key("Juventus Turin") == fb._team_key("Juventus")
    assert fb._team_key("FC Ararat-Armenia") == fb._team_key("Ararat - Armenia")
    assert fb._team_key("N.E.C.") == fb._team_key("NEC Nijmegen")
    assert fb._team_key("SK Sturm Graz") == fb._team_key("Sturm Graz")
    assert fb._team_key("AZ Alkmaar") == fb._team_key("AZ")
    assert fb._team_key("Olympique Marseille") == fb._team_key("Marseille")
    assert fb._team_key("RC Celta de Vigo") == fb._team_key("Celta")


def test_1x2_market_ignores_zero_point_and_matches_away_outcome():
    leg = {
        "participant_a": "Hapoel Be'er Sheva FC",
        "participant_b": "Juventus Turin",
        "market": "1x2",
        "selection": "Juventus Turin",
        "point": 0.0,
        "odds": 1.48,
    }
    event = {
        "event_id": "omonia-test",
        "home": "Hapoel Be'er Sheva",
        "away": "Juventus",
        "markets": [{
            "canonical_market": "1X2",
            "line": None,
            "outcomes": [{
                "canonical_outcome": "away",
                "key": "away",
                "odds": "1.48",
                "available": True,
            }],
        }],
    }
    assert fb._find_market(leg, event)["key"] == "away"


def test_team_key_maps_verified_fan_sport_transliterations():
    assert fb._team_key("Diriyah Club") == fb._team_key("Al Draih")
    assert fb._team_key("Al-Fayha FC") == fb._team_key("Al Feiha")
    assert fb._team_key("AC Omonia Nicosia") == fb._team_key("AC Omonia")
    assert fb._team_key("Celtic Glasgow") == fb._team_key("Celtic")


def test_booking_falls_back_from_fansport_to_sportybet_kenya(monkeypatch):
    calls = []
    slip = sample_slip()

    def fake_request(path, key, payload=None, timeout=25):
        if path.startswith("/usage"):
            return {"regular_credits": {"remaining": 5}, "api_credits": {"total_remaining": 0}}
        if path == "/bookmakers":
            return {"bookmakers": [
                {"key": "fansport", "name": "FanSport", "countries": ["KE"], "supports_book": True, "supports_search": True, "supports_markets": True, "supports_resolve": True},
                {"key": "sportybet_ke", "name": "SportyBet Kenya", "countries": ["KE"], "supports_book": True, "supports_search": True, "supports_markets": True, "supports_resolve": True},
            ]}
        calls.append((path, payload))
        if path == "/events/search":
            results = []
            for query in payload["queries"]:
                leg = next(
                    item for item in slip["legs"]
                    if query["q"] == item["participant_a"] + " vs " + item["participant_b"]
                )
                i = slip["legs"].index(leg) + 1
                if payload["bookmaker"] == "fansport":
                    markets = []
                else:
                    market = "Over/Under" if leg["market"] == "totals" else "Moneyline"
                    outcome = "over" if leg["selection"] == "Over" else (
                        "home" if leg["selection"] == "Lakers" else "draw"
                    )
                    markets = [{
                        "canonical_market": market,
                        "line": "2.5" if i == 1 else None,
                        "outcomes": [{
                            "canonical_outcome": outcome,
                            "key": f"fallback-{i}",
                            "odds": str(leg["odds"]),
                            "available": True,
                        }],
                    }]
                results.append({"events": [{
                    "event_id": f"e{i}",
                    "home": leg["participant_a"],
                    "away": leg["participant_b"],
                    "confidence": "exact",
                    "bookable": True,
                    "markets": markets,
                }]})
            return {"results": results}
        if path == "/resolve":
            assert payload["bookmaker"] == "sportybet_ke"
            return {"status": "ready", "plan_id": "fallback-plan", "summary": {"resolved": 3}}
        if path == "/book":
            assert payload["bookmaker"] == "sportybet_ke"
            return {"success": True, "verified": True, "code": "KE123", "total_odds": "7.18"}
        raise AssertionError(path)

    monkeypatch.delenv("FANSPORT_MBC_BOOKMAKERS", raising=False)
    monkeypatch.setattr(fb, "_request", fake_request)
    result = fb.create_fansport_booking_code(slip, "test-key")

    assert result["verified"] is True
    assert result["bookmaker"] == "SportyBet Kenya"
    assert result["bookmaker_key"] == "sportybet_ke"
    assert result["code"] == "KE123"
    assert [payload["bookmaker"] for path, payload in calls if path == "/events/search"] == [
        "fansport", "fansport", "fansport",
        "sportybet_ke", "sportybet_ke", "sportybet_ke",
    ]


def test_booking_skips_before_search_when_fewer_than_two_credits_remain(monkeypatch):
    calls = []
    def fake_request(path, key, payload=None, timeout=25):
        calls.append(path)
        if path.startswith("/usage"):
            return {"regular_credits": {"remaining": 1}, "api_credits": {"total_remaining": 0}}
        raise AssertionError("No fixture search should run without two booking credits.")

    monkeypatch.setattr(fb, "_request", fake_request)
    with pytest.raises(fb.FanSportBookingError, match="1 usable credit"):
        fb.create_fansport_booking_code(sample_slip(), "test-key")
    assert calls == ["/usage?charges_limit=1&charges_offset=0"]



def test_mixed_sport_slip_searches_each_sport_and_preserves_leg_order(monkeypatch):
    slip = {"legs": [
        {"sport_name": "Basketball", "participant_a": "Lakers", "participant_b": "Celtics",
         "market": "moneyline", "selection": "Lakers", "odds": 1.8,
         "kickoff": "2026-12-10T19:00:00Z"},
        {"sport_name": "Ice hockey", "participant_a": "Rangers", "participant_b": "Bruins",
         "market": "moneyline", "selection": "Bruins", "odds": 2.0,
         "kickoff": "2026-12-10T20:00:00Z"},
        {"sport_name": "Tennis", "participant_a": "Player A", "participant_b": "Player B",
         "market": "match_winner", "selection": "Player B", "odds": 1.9,
         "kickoff": "2026-12-10T21:00:00Z"},
    ]}
    search_sports = []
    def fake_request(path, key, payload=None, timeout=25):
        if path.startswith("/usage"):
            return {"regular_credits": {"remaining": 5}, "api_credits": {"total_remaining": 0}}
        if path == "/bookmakers":
            return {"bookmakers": [
                {"key": "fansport", "name": "FanSport", "countries": ["KE"],
                 "supports_book": True, "supports_search": True,
                 "supports_markets": True, "supports_resolve": True},
            ]}
        if path == "/events/search":
            sport = payload["sport"]
            search_sports.append(sport)
            leg = next(x for x in slip["legs"] if fb._sport_key(x) == sport)
            outcome = "home" if leg["selection"] == leg["participant_a"] else "away"
            market = "Match Winner" if sport == "tennis" else "Moneyline"
            return {"results": [{"events": [{
                "event_id": "event-" + sport,
                "home": leg["participant_a"], "away": leg["participant_b"],
                "confidence": "exact", "bookable": True,
                "markets": [{"canonical_market": market, "line": None,
                    "outcomes": [{"canonical_outcome": outcome, "key": "key-" + sport,
                                  "odds": str(leg["odds"]), "available": True}]}],
            }]}]}
        if path == "/resolve":
            assert [pick["key"] for pick in payload["picks"]] == [
                "key-basketball", "key-ice_hockey", "key-tennis"
            ]
            return {"status": "ready", "plan_id": "mixed-plan", "summary": {"resolved": 3}}
        if path == "/book":
            return {"success": True, "verified": True, "code": "MIXED123"}
        raise AssertionError(path)
    monkeypatch.setattr(fb, "_request", fake_request)
    result = fb.create_fansport_booking_code(slip, "test-key")
    assert search_sports == ["basketball", "ice_hockey", "tennis"]
    assert result["verified"] is True
    assert result["code"] == "MIXED123"


@pytest.mark.parametrize("label,expected", [
    ("Football", "football"), ("Basketball", "basketball"),
    ("Tennis", "tennis"), ("Baseball", "baseball"),
    ("Ice hockey", "ice_hockey"), ("American football", "american_football"),
    ("Cricket", "cricket"), ("Rugby league", "rugby_league"),
    ("Rugby union", "rugby_union"), ("Handball", "handball"),
    ("Aussie rules", "aussie_rules"), ("Lacrosse", "lacrosse"),
    ("Mixed martial arts", "mma"), ("Boxing", "boxing"),
])
def test_all_registered_sports_map_to_provider_sport_slugs(label, expected):
    assert fb._sport_key({"sport_name": label}) == expected



def test_team_key_maps_verified_saudi_club_display_variants():
    assert fb._team_key("Al-Qadsiah") == fb._team_key("Al-Qadisiyah")
    assert fb._team_key("Al-Fateh") == fb._team_key("Al-Fateh Al-Ahsa")
    assert fb._team_key("Al-Hilal") == fb._team_key("Al Hilal SFC")
    assert fb._team_key("Al-Hilal") == fb._team_key("Al-Hilal Riyadh")
    assert fb._team_key("Viktoria Plzeň") == fb._team_key("Viktoria Plzen")


def test_team_key_maps_verified_euroleague_display_aliases():
    assert fb._team_key("BC Zalgiris Kaunas") == fb._team_key("Zalgiris")
    assert fb._team_key("Baskonia Vitoria-Gasteiz") == fb._team_key("Saski Baskonia")



def test_fight_winner_market_alias_includes_bookmaker_winner_markets():
    assert fb._market_aliases("fight_winner") == {
        "fight winner", "winner", "moneyline", "match winner"
    }



def test_team_key_maps_az_alkmaar_bookmaker_alias():
    assert fb._team_key("AZ Alkmaar") == fb._team_key("Alkmaar")


def test_stops_bookmaker_rotation_after_unverified_booking_write(monkeypatch):
    attempts = []
    monkeypatch.setattr(
        fb, "_request",
        lambda path, key, payload=None, timeout=25: {
            "regular_credits": {"remaining": 5},
            "api_credits": {"total_remaining": 0},
            "charge_order": "plan_only",
        },
    )
    monkeypatch.setattr(
        fb, "_kenya_bookmaker_targets",
        lambda key: [("sportybet_ke", "SportyBet Kenya"), ("betpawa", "BetPawa")],
    )
    def failed_write(slip, key, bookmaker_key, bookmaker_name):
        attempts.append(bookmaker_key)
        raise fb.FanSportBookingError(
            f"{bookmaker_name} booking code was not verified by load-back."
        )
    monkeypatch.setattr(fb, "_create_code_for_bookmaker", failed_write)

    with pytest.raises(fb.FanSportBookingError, match="No configured bookmaker produced a verified code"):
        fb.create_fansport_booking_code(sample_slip(), "secret")

    assert attempts == ["sportybet_ke"]


def test_stops_bookmaker_rotation_after_uncertain_transport_failure(monkeypatch):
    attempts = []
    monkeypatch.setattr(
        fb, "_request",
        lambda path, key, payload=None, timeout=25: {
            "regular_credits": {"remaining": 5},
            "api_credits": {"total_remaining": 0},
            "charge_order": "plan_only",
        },
    )
    monkeypatch.setattr(
        fb, "_kenya_bookmaker_targets",
        lambda key: [("sportybet_ke", "SportyBet Kenya"), ("betpawa", "BetPawa")],
    )

    def failed_write(slip, key, bookmaker_key, bookmaker_name):
        attempts.append(bookmaker_key)
        raise fb.FanSportBookingError("Manage Bet Codes API request failed: connection reset")

    monkeypatch.setattr(fb, "_create_code_for_bookmaker", failed_write)
    with pytest.raises(fb.FanSportBookingError, match="No configured bookmaker produced"):
        fb.create_fansport_booking_code(sample_slip(), "secret")
    assert attempts == ["sportybet_ke"]



def test_manage_bet_codes_maps_all_registered_sport_families():
    expected = {
        "football": "football",
        "basketball": "basketball",
        "tennis": "tennis",
        "baseball": "baseball",
        "ice hockey": "ice_hockey",
        "american football": "american_football",
        "cricket": "cricket",
        "rugby league": "rugby_league",
        "rugby union": "rugby_union",
        "handball": "handball",
        "aussie rules": "aussie_rules",
        "lacrosse": "lacrosse",
        "mma": "mma",
        "boxing": "boxing",
    }
    for sport, provider_key in expected.items():
        assert fb._sport_key({"sport": sport}) == provider_key


def test_manage_bet_codes_rejects_unknown_sport_instead_of_guessing():
    with pytest.raises(fb.FanSportBookingError, match="not configured"):
        fb._sport_key({"sport": "unknown sport"})



def test_code_flow_accepts_two_legs_and_verifies_exact_count(monkeypatch):
    slip = {"legs": sample_slip()["legs"][:2]}
    calls = []

    def fake_request(path, key, payload=None, timeout=25):
        if path.startswith("/usage"):
            return {"regular_credits": {"remaining": 5}, "api_credits": {"total_remaining": 0}}
        if path == "/bookmakers":
            return {"bookmakers": [
                {"key": "fansport", "name": "FanSport", "countries": ["KE"], "supports_book": True, "supports_search": True, "supports_markets": True, "supports_resolve": True},
            ]}
        calls.append((path, payload))
        if path == "/events/search":
            leg = next(item for item in slip["legs"] if payload["queries"][0]["q"] == item["participant_a"] + " vs " + item["participant_b"])
            index = slip["legs"].index(leg) + 1
            market = "Over/Under" if leg["market"] == "totals" else "Moneyline"
            outcome = "over" if leg["selection"] == "Over" else "home"
            return {"results": [{"events": [{
                "event_id": f"two-{index}", "home": leg["participant_a"], "away": leg["participant_b"],
                "confidence": "exact", "bookable": True,
                "markets": [{"canonical_market": market, "line": "2.5" if index == 1 else None,
                    "outcomes": [{"canonical_outcome": outcome, "key": f"two-k{index}",
                                  "odds": str(leg["odds"]), "available": True}]}],
            }]}]}
        if path == "/resolve":
            assert len(payload["picks"]) == 2
            return {"status": "ready", "plan_id": "two-plan", "summary": {"resolved": 2}}
        if path == "/book":
            return {"success": True, "verified": True, "code": "TWOLEG", "total_odds": "3.42"}
        raise AssertionError(path)

    monkeypatch.setattr(fb, "_request", fake_request)
    monkeypatch.setattr(fb, "_kenya_bookmaker_targets", lambda key: [("fansport", "FanSport")])
    result = fb._create_code_for_bookmaker(slip, "test-key", "fansport", "FanSport")
    assert result["verified"] is True
    assert result["code"] == "TWOLEG"
    assert len(calls[-2][1]["picks"]) == 2
