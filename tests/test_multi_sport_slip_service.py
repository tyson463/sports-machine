from datetime import datetime, timedelta, timezone

import pytest

import multi_sport_slip_service as slip_service

from sports_market_store import connect, record_event, record_event_result, record_market_quote
from multi_sport_slip_service import build_multi_sport_slips


def seed(connection, now, *, event_id, sport, competition, a, b, market, outcomes, age=0, provider="the_odds_api", bookmakers=("book_a", "book_b", "book_c"), providers_by_bookmaker=None):
    observed = (now - timedelta(minutes=age)).isoformat()
    record_event(connection, {
        "event_id": event_id, "competition_id": competition, "sport": sport,
        "start_time": (now + timedelta(hours=5)).isoformat(),
        "home_or_player_a": a, "away_or_player_b": b, "status": "scheduled",
        "provider": provider, "source_observed_at": observed,
    })
    for bookmaker in bookmakers:
        for selection, odds, point in outcomes:
            record_market_quote(connection, {
                "event_id": event_id, "competition_id": competition, "sport": sport,
                "market": market, "selection": selection, "odds": odds,
                "provider": (providers_by_bookmaker or {}).get(bookmaker, provider), "bookmaker": bookmaker,
                "point": point, "captured_at": observed,
            })


@pytest.fixture
def db():
    connection = connect(":memory:")
    yield connection
    connection.close()


def test_outcome_matches_moviodds_abbreviations_to_canonical_nba_and_nhl_names():
    nba = {
        "sport": "basketball",
        "participant_a": "BOS Celtics",
        "participant_b": "WAS Wizards",
    }
    assert slip_service._outcome("moneyline", "Boston Celtics", nba) == "a"
    assert slip_service._outcome("moneyline", "Bos Celtics", nba) == "a"
    assert slip_service._outcome("moneyline", "Washington Wizards", nba) == "b"
    assert slip_service._outcome("moneyline", "Was Wizards", nba) == "b"

    nhl = {
        "sport": "ice_hockey",
        "participant_a": "Phi Flyers",
        "participant_b": "NY Rangers",
    }
    assert slip_service._outcome("moneyline", "Philadelphia Flyers", nhl) == "a"
    assert slip_service._outcome("moneyline", "New York Rangers", nhl) == "b"


def test_rejects_consensus_only_cross_sport_slip_without_real_price_edges(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(db, now, event_id="nba-1", sport="basketball", competition="nba",
         a="Boston", b="New York", market="moneyline",
         outcomes=[("Boston", 1.5, None), ("New York", 2.8, None)])
    seed(db, now, event_id="atp-1", sport="tennis", competition="atp_tour",
         a="Player A", b="Player B", market="match_winner",
         outcomes=[("Player A", 1.5, None), ("Player B", 2.8, None)])
    seed(db, now, event_id="epl-1", sport="football", competition="eng_premier_league",
         a="Arsenal", b="Chelsea", market="1x2",
         outcomes=[("Arsenal", 1.35, None), ("Chelsea", 5.0, None), ("Draw", 5.5, None)])
    seed(db, now, event_id="epl-1", sport="football", competition="eng_premier_league",
         a="Arsenal", b="Chelsea", market="totals",
         outcomes=[("Over", 1.35, 2.5), ("Under", 5.5, 2.5)])

    result = build_multi_sport_slips(db, now=now)

    assert result["status"] == "no_qualifying_slips"
    assert result["sports_considered"] == 14
    assert result["sports_with_candidates"] == 3
    assert result["sports_used_in_proposals"] == 0
    assert result["candidate_count"] == 6
    assert result["eligible_slip_count"] == 0
    assert result["slips"] == []
    unvalidated = next(item for item in result["candidate_pool"] if item["market"] == "1x2")
    assert unvalidated["slip_eligible"] is False
    assert "no_validated_independent_model" in unvalidated["slip_exclusion_reasons"]
    # Raw candidates may pass market-only diagnostics; the publication gate still requires a validated independent model.


def test_bet365_only_basketball_is_not_customer_slip_eligible(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(
        db, now, event_id="moviodds-nba", sport="basketball", competition="nba",
        a="Boston Celtics", b="New York Knicks", market="moneyline",
        outcomes=[("Boston Celtics", 1.7, None), ("New York Knicks", 2.2, None)],
        provider="moviodds", bookmakers=("bet365",),
    )

    result = build_multi_sport_slips(db, now=now, sports=["basketball"])

    assert result["candidate_count"] == 0
    assert result["candidate_pool"] == []
    assert result["sport_coverage"]["basketball"]["qualified_candidates"] == 0


def test_arbitrary_single_book_basketball_feed_does_not_bypass_minimum(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(
        db, now, event_id="unverified-nba", sport="basketball", competition="nba",
        a="Boston Celtics", b="New York Knicks", market="moneyline",
        outcomes=[("Boston Celtics", 1.7, None), ("New York Knicks", 2.2, None)],
        provider="unverified", bookmakers=("book_a",),
    )

    result = build_multi_sport_slips(db, now=now, sports=["basketball"])

    assert result["candidate_pool"] == []


def test_consensus_only_candidates_cannot_create_a_two_leg_slip(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    for event_id in ("nba-qualified-1", "nba-qualified-2"):
        seed(
            db, now, event_id=event_id, sport="basketball", competition="nba",
            a="Boston Celtics", b="New York Knicks", market="moneyline",
            outcomes=[("Boston Celtics", 1.7, None), ("New York Knicks", 4.0, None)],
        )
    # This creates a valid market candidate, but it fails the 2% price-edge
    # requirement. It must not force the valid basketball slip to include tennis.
    seed(
        db, now, event_id="tennis-unqualified", sport="tennis", competition="atp_tour",
        a="Player A", b="Player B", market="match_winner",
        outcomes=[("Player A", 1.5, None), ("Player B", 2.8, None)],
    )

    result = build_multi_sport_slips(db, now=now)

    assert result["sports_with_candidates"] == 2
    assert result["slip_eligible_candidate_count"] == 0
    assert result["eligible_slip_count"] == 0
    assert result["slips"] == []
    assert all("no_validated_independent_model" in item["slip_exclusion_reasons"] for item in result["candidate_pool"])


def test_two_distinct_consensus_only_fixtures_cannot_produce_a_two_leg_slip(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(db, now, event_id="nba-only", sport="basketball", competition="nba",
         a="Boston", b="New York", market="moneyline",
         outcomes=[("Boston", 1.7, None), ("New York", 4.0, None)])
    seed(db, now, event_id="atp-only", sport="tennis", competition="atp_tour",
         a="Player A", b="Player B", market="match_winner",
         outcomes=[("Player A", 1.7, None), ("Player B", 4.0, None)])

    result = build_multi_sport_slips(db, now=now)

    assert result["candidate_count"] == 2
    assert result["filters"]["legs_per_slip"] == [2, 3]
    assert result["possible_slips_by_leg_count"]["2"] == 0
    assert result["slips"] == []
    assert result["slip_eligible_candidate_count"] == 0


def test_reports_event_join_and_bookmaker_gate_diagnostics(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(
        db, now, event_id="tennis-diagnostic", sport="tennis",
        competition="atp_tour", a="Player A", b="Player B",
        market="match_winner",
        outcomes=[("Player A", 1.5, None), ("Player B", 2.8, None)],
        bookmakers=("book_a", "book_b"),
    )

    result = build_multi_sport_slips(db, now=now, sports=["tennis"])
    diagnostic = result["filters"]["candidate_diagnostics"]["tennis"]

    assert diagnostic["fresh_quote_groups"] == 1
    assert diagnostic["groups_with_matching_event"] == 1
    assert diagnostic["groups_meeting_bookmaker_count"] == 0
    assert diagnostic["groups_with_one_bookmaker"] == 0
    assert diagnostic["groups_with_two_bookmakers"] == 1
    assert diagnostic["groups_with_three_or_more_bookmakers"] == 0
    sample = diagnostic["sample_incomplete_groups"][0]
    assert sample["bookmakers"] == ["book_a", "book_b"]
    assert sample["providers"] == ["the_odds_api"]
    assert sample["selections_by_bookmaker"]["book_a"] == ["player a", "player b"]
    assert diagnostic["groups_producing_candidate"] == 0


def test_supports_over_under_totals_with_matching_line(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(db, now, event_id="nba-total", sport="basketball", competition="nba",
         a="Boston", b="New York", market="game_totals",
         outcomes=[("Over", 1.7, 220.5), ("Under", 2.1, 220.5)])

    result = build_multi_sport_slips(db, now=now)

    assert result["raw_market_candidate_count"] == 1
    assert result["candidate_pool"][0]["market"] == "game_totals"
    assert result["candidate_pool"][0]["point"] == 220.5


def test_sports_without_fresh_quotes_are_reported_not_fabricated(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(db, now, event_id="nba-stale", sport="basketball", competition="nba",
         a="Boston", b="New York", market="moneyline",
         outcomes=[("Boston", 1.6, None), ("New York", 2.4, None)], age=500)

    result = build_multi_sport_slips(db, now=now)

    assert result["status"] == "no_qualifying_slips"
    assert result["candidate_pool"] == []
    assert result["sport_coverage"]["basketball"]["status"] == "no_qualifying_live_data"
    assert result["automated_bet_placement"] is False



def test_rejects_quotes_older_than_15_minutes_by_default(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(
        db, now, event_id="nba-just-stale", sport="basketball", competition="nba",
        a="Boston Celtics", b="New York Knicks", market="moneyline",
        outcomes=[("Boston Celtics", 1.7, None), ("New York Knicks", 2.2, None)],
        age=16, provider="moviodds", bookmakers=("bet365",),
    )

    result = build_multi_sport_slips(db, now=now, sports=["basketball"])

    assert result["candidate_pool"] == []
    assert result["sport_coverage"]["basketball"]["qualified_candidates"] == 0

def test_excludes_ukrainian_football_team_from_multi_sport_candidates(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(db, now, event_id="ukraine", sport="football", competition="eng_premier_league",
         a="Shakhtar Donetsk", b="Home Side", market="1x2",
         outcomes=[("Shakhtar Donetsk", 1.6, None), ("Draw", 4.0, None), ("Home Side", 5.0, None)])
    result = build_multi_sport_slips(db, now=now)
    assert result["candidate_pool"] == []



def test_kenya_pair_from_one_shared_provider_does_not_count_as_independent(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(db, now, event_id="kenya-pair-shared", sport="football", competition="eng_premier_league",
         a="Arsenal", b="Chelsea", market="totals",
         outcomes=[("Over", 1.4, 2.5), ("Under", 4.0, 2.5)],
         provider="kenya_bookmakers", bookmakers=("BetPawa Kenya", "SportyBet Kenya"))
    result = build_multi_sport_slips(db, now=now, sports=["football"])
    assert result["candidate_count"] == 0
    assert result["candidate_pool"] == []


def test_verified_kenya_pair_uses_two_independent_bookmaker_feeds(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(db, now, event_id="kenya-pair-independent", sport="football", competition="eng_premier_league",
         a="Arsenal", b="Chelsea", market="totals",
         outcomes=[("Over", 1.4, 2.5), ("Under", 4.0, 2.5)],
         bookmakers=("BetPawa Kenya", "SportyBet Kenya"),
         providers_by_bookmaker={"BetPawa Kenya": "betpawa", "SportyBet Kenya": "sportybet"})
    result = build_multi_sport_slips(db, now=now, sports=["football"])
    assert result["candidate_count"] == 1
    candidate = result["candidate_pool"][0]
    assert candidate["bookmaker_count"] == 2
    assert candidate["market_consensus_probability"] >= 0.68
    assert candidate["market_price_edge"] >= 0.02
    assert candidate["price_edge_method"] == "leave_best_price_bookmaker_out_single_independent_book"
    assert len(candidate["price_reference_bookmakers"]) == 1
    assert candidate["best_price_bookmaker"].casefold() not in candidate["price_reference_bookmakers"]
    assert candidate["slip_eligible"] is False
    assert "no_validated_independent_model" in candidate["slip_exclusion_reasons"]


def test_arbitrary_two_bookmaker_football_feed_still_requires_three_books(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(db, now, event_id="unverified-pair", sport="football", competition="eng_premier_league",
         a="Arsenal", b="Chelsea", market="1x2",
         outcomes=[("Arsenal", 1.8, None), ("Chelsea", 2.6, None), ("Draw", 3.8, None)],
         bookmakers=("book_a", "book_b"))
    result = build_multi_sport_slips(db, now=now, sports=["football"])
    assert result["candidate_pool"] == []

def test_unknown_sport_filter_is_rejected(db):
    with pytest.raises(ValueError, match="unknown sports"):
        build_multi_sport_slips(
            db, now=datetime(2026, 12, 9, 10, tzinfo=timezone.utc), sports=["esports"]
        )

def test_cricket_draw_is_included_in_three_way_match_winner_consensus(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(db, now, event_id="test-match", sport="cricket",
         competition="cricket_test_match", a="India", b="Australia",
         market="match_winner",
         outcomes=[("India", 1.7, None), ("Australia", 3.5, None), ("Draw", 3.5, None)])
    result = build_multi_sport_slips(db, now=now)
    assert len(result["candidate_pool"]) == 1
    assert result["candidate_pool"][0]["selection"] == "India"
    assert result["candidate_pool"][0]["market_consensus_probability"] == pytest.approx(0.507246)



def test_retains_multiple_market_options_for_one_fixture_without_combining_them(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(db, now, event_id="nba-multi", sport="basketball", competition="nba",
         a="Boston", b="New York", market="moneyline",
         outcomes=[("Boston", 1.6, None), ("New York", 2.4, None)])
    seed(db, now, event_id="nba-multi", sport="basketball", competition="nba",
         a="Boston", b="New York", market="game_totals",
         outcomes=[("Over", 1.7, 220.5), ("Under", 2.1, 220.5)])

    result = build_multi_sport_slips(db, now=now)

    assert result["raw_market_candidate_count"] == 2
    assert result["candidate_count"] == 3
    assert {item["market"] for item in result["candidate_pool"]} == {
        "moneyline", "game_totals"
    }
    assert result["eligible_slip_count"] == 0


def test_supports_both_teams_to_score_binary_market(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(db, now, event_id="soccer-btts", sport="football",
         competition="eng_premier_league", a="Home", b="Away",
         market="both_teams_to_score",
         outcomes=[("Yes", 1.65, None), ("No", 2.2, None)])

    result = build_multi_sport_slips(db, now=now)

    assert result["candidate_count"] == 1
    assert result["candidate_pool"][0]["market"] == "both_teams_to_score"
    assert result["candidate_pool"][0]["selection"] == "Yes"
    assert result["candidate_pool"][0]["market_consensus_probability"] < 0.60
    assert result["slip_eligible_candidate_count"] == 0



def test_quarantines_known_provider_competition_mismatch(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(
        db, now, event_id="oddspapi:id1000238675019760",
        sport="football", competition="eng_premier_league",
        a="AL Tadamon Sour", b="Al Hikma", market="totals",
        outcomes=[("Over", 1.7, 2.5), ("Under", 2.1, 2.5)],
        provider="oddspapi",
    )
    result = build_multi_sport_slips(db, now=now)
    assert result["candidate_pool"] == []



def test_supports_two_way_half_point_spread_market(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(
        db, now, event_id="nba-spread", sport="basketball", competition="nba",
        a="Boston Celtics", b="New York Knicks", market="spread",
        outcomes=[("Boston Celtics", 1.7, -3.5), ("New York Knicks", 2.1, -3.5)],
    )
    result = build_multi_sport_slips(db, now=now)
    assert result["candidate_count"] == 1
    candidate = result["candidate_pool"][0]
    assert candidate["market"] == "spread"
    assert candidate["point"] == -3.5
    assert candidate["selection"] == "Boston Celtics (-3.5)"


@pytest.mark.parametrize("line", [-3.0, -3.25, 3.75])
def test_rejects_whole_and_quarter_handicap_lines(db, line):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(
        db, now, event_id=f"nba-spread-{line}", sport="basketball", competition="nba",
        a="Boston Celtics", b="New York Knicks", market="spread",
        outcomes=[("Boston Celtics", 1.7, line), ("New York Knicks", 2.1, line)],
    )
    result = build_multi_sport_slips(db, now=now)
    assert result["candidate_pool"] == []



def test_supports_double_chance_three_outcome_market(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(
        db, now, event_id="soccer-double-chance", sport="football",
        competition="eng_premier_league", a="Boston", b="New York",
        market="1x2",
        outcomes=[("Boston", 1.4, None), ("Draw", 4.5, None), ("New York", 6.0, None)],
    )
    seed(
        db, now, event_id="soccer-double-chance", sport="football",
        competition="eng_premier_league", a="Boston", b="New York",
        market="double_chance",
        outcomes=[("1X", 1.3, None), ("12", 4.5, None), ("X2", 5.0, None)],
    )
    result = build_multi_sport_slips(db, now=now)
    assert result["candidate_count"] == 2
    candidate = next(item for item in result["candidate_pool"] if item["market"] == "double_chance")
    assert candidate["selection"] == "Boston or Draw"
    assert candidate["probability_source"] == "derived_from_1x2_no_vig_consensus"


def test_supports_two_way_draw_no_bet_market(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(
        db, now, event_id="soccer-dnb", sport="football",
        competition="eng_premier_league", a="Boston", b="New York",
        market="draw_no_bet",
        outcomes=[("Boston", 1.65, None), ("New York", 2.2, None)],
    )
    result = build_multi_sport_slips(db, now=now)
    assert result["candidate_count"] == 2
    candidate = next(item for item in result["candidate_pool"] if item["market"] == "draw_no_bet")
    assert candidate["selection"] in {"Boston", "New York"}



def test_reports_expanded_supported_market_families(db):
    result = build_multi_sport_slips(
        db, now=datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    )
    assert set(result["filters"]["market_families"]) == {
        "winner", "over_under", "handicap", "double_chance", "binary"
    }
    assert {
        "spread", "asian_handicap", "double_chance", "draw_no_bet",
        "both_teams_to_score", "totals", "corners", "cards",
    }.issubset(set(result["filters"]["supported_markets"]))



def test_builds_three_leg_high_odds_tier_without_faking_confidence(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    for index in range(1, 4):
        seed(
            db, now, event_id=f"football-high-{index}", sport="football",
            competition="eng_premier_league", a=f"Home {index}", b=f"Away {index}",
            market="1x2",
            outcomes=[
                (f"Home {index}", 2.0, None),
                (f"Away {index}", 2.0, None),
                ("Draw", 4.0, None),
            ],
        )

    result = build_multi_sport_slips(db, now=now)

    assert result["candidate_count"] == 6
    assert result["slip_eligible_candidate_count"] == 0
    assert result["eligible_slip_count"] == 0
    assert result["slips"] == []


def test_candidate_reports_best_bookmaker_price_and_market_price_edge(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(
        db, now, event_id="price-edge", sport="basketball", competition="nba",
        a="Boston", b="New York", market="moneyline",
        outcomes=[("Boston", 1.7, None), ("New York", 2.2, None)],
    )
    result = build_multi_sport_slips(db, now=now)
    candidate = result["candidate_pool"][0]
    assert candidate["odds"] == 1.7
    assert candidate["median_market_odds"] == 1.7
    assert candidate["best_price_bookmaker"] in {"book_a", "book_b", "book_c"}
    assert isinstance(candidate["market_price_edge"], float)
    assert candidate["price_value_signal"] in {"POSITIVE_CONSENSUS_DIAGNOSTIC_ONLY", "NO_CLEAR_CONSENSUS_EDGE"}
    assert candidate["slip_eligible"] is False
    assert "no_validated_independent_model" in candidate["slip_exclusion_reasons"]


def test_price_edge_uses_two_other_books_not_the_best_price_book(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    observed = now.isoformat()
    record_event(db, {
        "event_id": "leave-one-out-edge", "competition_id": "nba",
        "sport": "basketball",
        "start_time": (now + timedelta(hours=5)).isoformat(),
        "home_or_player_a": "Boston", "away_or_player_b": "New York",
        "status": "scheduled", "provider": "test", "source_observed_at": observed,
    })
    prices = {
        "best_price_book": [("Boston", 1.6), ("New York", 1.9)],
        "reference_book_1": [("Boston", 4.0), ("New York", 1.4)],
        "reference_book_2": [("Boston", 4.0), ("New York", 1.4)],
    }
    for bookmaker, selections in prices.items():
        for selection, odds in selections:
            record_market_quote(db, {
                "event_id": "leave-one-out-edge", "competition_id": "nba",
                "sport": "basketball", "market": "moneyline",
                "selection": selection, "odds": odds, "provider": "test",
                "bookmaker": bookmaker, "captured_at": observed,
            })

    result = build_multi_sport_slips(db, now=now)
    candidate = result["candidate_pool"][0]
    assert candidate["selection"] == "New York"
    assert candidate["best_price_bookmaker"] == "best_price_book"
    assert candidate["price_edge_method"] == "leave_best_price_bookmaker_out_no_vig_consensus"
    assert candidate["price_reference_bookmakers"] == ["reference_book_1", "reference_book_2"]
    assert candidate["market_price_edge"] >= 0.02
    assert candidate["slip_eligible"] is False
    assert "no_validated_independent_model" in candidate["slip_exclusion_reasons"]


def test_allowed_market_filter_limits_candidate_pool_to_booker_supported_markets(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(db, now, event_id="market-filter-1", sport="football", competition="eng_premier_league",
         a="Arsenal", b="Chelsea", market="1x2",
         outcomes=[("Arsenal", 1.8, None), ("Chelsea", 2.6, None), ("Draw", 3.8, None)])
    seed(db, now, event_id="market-filter-2", sport="football", competition="eng_premier_league",
         a="Liverpool", b="Everton", market="totals",
         outcomes=[("Over", 1.8, 2.5), ("Under", 2.1, 2.5)])
    result = build_multi_sport_slips(db, now=now, allowed_markets={"1x2"})
    assert result["candidate_pool"]
    assert {item["market"] for item in result["candidate_pool"]} == {"1x2"}
    assert result["filters"]["allowed_markets"] == ["1x2"]


def test_prediction_markets_and_exchanges_do_not_count_as_sportsbooks(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    event = {
        "event_id": "prediction-only",
        "competition_id": "eng_premier_league",
        "sport": "football",
        "start_time": (now + timedelta(hours=5)).isoformat(),
        "home_or_player_a": "Arsenal",
        "away_or_player_b": "Chelsea",
        "status": "scheduled",
        "provider": "oddspapi",
        "source_observed_at": now.isoformat(),
    }
    record_event(db, event)
    for bookmaker in ("kalshi", "polymarket", "betfair-ex"):
        for selection, odds in (("Arsenal", 1.8), ("Chelsea", 2.6), ("Draw", 3.8)):
            record_market_quote(db, {
                "event_id": "prediction-only",
                "competition_id": "eng_premier_league",
                "sport": "football",
                "market": "1x2",
                "selection": selection,
                "odds": odds,
                "provider": "oddspapi",
                "bookmaker": bookmaker,
                "captured_at": now.isoformat(),
            })
    result = build_multi_sport_slips(db, now=now)
    assert result["candidate_pool"] == []



def test_market_quote_scan_is_scoped_to_fresh_supported_sports_and_columns(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(
        db, now, event_id="fresh-basketball", sport="basketball",
        competition="nba", a="Boston", b="New York", market="moneyline",
        outcomes=[("Boston", 1.6, None), ("New York", 2.4, None)],
    )
    seed(
        db, now - timedelta(hours=12), event_id="old-football",
        sport="football", competition="eng_premier_league",
        a="Arsenal", b="Chelsea", market="1x2",
        outcomes=[("Arsenal", 1.6, None), ("Chelsea", 2.4, None), ("Draw", 4.0, None)],
    )

    class QueryRecordingConnection:
        def __init__(self, wrapped):
            self.wrapped = wrapped
            self.quote_query = None

        def execute(self, sql, params=()):
            if "FROM sport_market_quotes" in sql:
                self.quote_query = (sql, params)
            return self.wrapped.execute(sql, params)

    recording = QueryRecordingConnection(db)
    result = build_multi_sport_slips(
        recording, now=now, sports=["basketball"], max_quote_age_minutes=15
    )

    assert result["candidate_count"] == 2
    assert result["candidate_pool"][0]["event_id"] == "fresh-basketball"
    sql, params = recording.quote_query
    assert "captured_at >= ?" in sql
    assert "sport IN (" in sql
    assert "payload_json" not in sql
    assert "basketball" in params
    assert "football" not in params



def test_ignores_historical_event_observations_outside_bounded_scan(db):
    now = datetime(2026, 12, 10, 10, tzinfo=timezone.utc)
    seed(db, now - timedelta(days=20), event_id="old-event", sport="football",
         competition="eng_premier_league", a="Old A", b="Old B", market="1x2",
         outcomes=[("Old A", 1.5, None), ("Old B", 2.5, None), ("Draw", 3.5, None)])
    result = build_multi_sport_slips(db, now=now)
    assert result["candidate_pool"] == []
    assert result["sport_coverage"]["football"]["events_in_horizon"] == 0


def test_event_scan_uses_only_latest_observation_per_fixture(db):
    now = datetime(2026, 12, 10, 10, tzinfo=timezone.utc)
    seed(db, now - timedelta(days=2), event_id="same-event", sport="football",
         competition="eng_premier_league", a="Old Home", b="Old Away", market="1x2",
         outcomes=[("Old Home", 1.5, None), ("Old Away", 2.5, None), ("Draw", 3.5, None)])
    seed(db, now - timedelta(hours=1), event_id="same-event", sport="football",
         competition="eng_premier_league", a="Current Home", b="Current Away", market="1x2",
         outcomes=[("Current Home", 1.5, None), ("Current Away", 2.5, None), ("Draw", 3.5, None)])

    # This test isolates event-observation selection; use a wider quote window
    # so the one-hour-old snapshot remains eligible independently of the 15m default.
    result = build_multi_sport_slips(db, now=now, max_quote_age_minutes=360)
    assert result["sport_coverage"]["football"]["events_in_horizon"] == 1
    assert result["candidate_pool"][0]["participant_a"] == "Current Home"


def test_football_selector_rejects_market_with_less_than_60_percent_consensus(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(
        db, now, event_id="low-prob-football", sport="football",
        competition="eng_premier_league", a="Home", b="Away", market="1x2",
        outcomes=[("Home", 2.0, None), ("Away", 2.0, None), ("Draw", 4.0, None)],
    )
    result = build_multi_sport_slips(db, now=now, sports=["football"])
    assert result["candidate_count"] == 2
    assert all(item["market_consensus_probability"] < 0.55 for item in result["candidate_pool"])
    assert result["slip_eligible_candidate_count"] == 0
    assert result["filters"]["minimum_football_market_consensus_probability"] == 0.68
    assert result["eligible_slip_count"] == 0


def test_football_goal_market_is_retained_when_consensus_probability_is_high(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(
        db, now, event_id="high-prob-goals", sport="football",
        competition="eng_premier_league", a="Home", b="Away", market="totals",
        outcomes=[("Over", 1.35, 2.5), ("Under", 3.2, 2.5)],
    )
    result = build_multi_sport_slips(db, now=now, sports=["football"])
    assert result["candidate_count"] == 1
    assert result["candidate_pool"][0]["market"] == "totals"
    assert result["candidate_pool"][0]["selection"] == "Over"


def test_double_chance_probability_is_derived_from_1x2_not_overlapping_prices(db):
    now = datetime(2026, 12, 11, 10, tzinfo=timezone.utc)
    books = ("SportyBet Kenya", "BetPawa Kenya", "Independent Book C")
    for bookmaker in books:
        seed(
            db, now, event_id="dc-derived-1", sport="football",
            competition="eng_premier_league", a="Home", b="Away",
            market="1x2",
            outcomes=[("Home", 1.5, None), ("Draw", 4.0, None), ("Away", 6.0, None)],
            bookmakers=(bookmaker,),
        )
        seed(
            db, now, event_id="dc-derived-1", sport="football",
            competition="eng_premier_league", a="Home", b="Away",
            market="double_chance",
            outcomes=[("1X", 1.35, None), ("12", 1.5, None), ("X2", 2.0, None)],
            bookmakers=(bookmaker,),
        )

    result = build_multi_sport_slips(
        db, now=now, sports=["football"],
        allowed_markets=["1x2", "double_chance"],
    )
    candidates = [item for item in result["candidate_pool"] if item["market"] == "double_chance"]
    assert len(candidates) == 3
    assert next(item for item in candidates if item["selection"] == "Home or Away")["market_consensus_probability"] == pytest.approx(0.769230, abs=1e-5)
    assert candidates[0]["market_consensus_probability"] == pytest.approx(0.769230, abs=1e-5)
    assert candidates[0]["probability_source"] == "derived_from_1x2_no_vig_consensus"


def test_non_football_market_below_sixty_percent_is_audit_only(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(
        db, now, event_id="mid-prob-basketball", sport="basketball",
        competition="nba", a="Boston", b="New York", market="moneyline",
        outcomes=[("Boston", 1.85, None), ("New York", 1.95, None)],
    )
    result = build_multi_sport_slips(db, now=now, sports=["basketball"])
    assert result["candidate_count"] == 2
    candidate = next(item for item in result["candidate_pool"] if item["selection"] == "Boston")
    assert candidate["market_consensus_probability"] < 0.60
    assert candidate["slip_eligible"] is False
    assert "no_validated_independent_model" in candidate["slip_exclusion_reasons"]
    assert result["filters"]["diagnostic_minimum_market_consensus_probability"] == 0.60


def test_generates_two_or_three_leg_structures(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(db, now, event_id="nba-three-1", sport="basketball", competition="nba",
         a="Boston", b="New York", market="moneyline",
         outcomes=[("Boston", 1.7, None), ("New York", 4.0, None)])
    seed(db, now, event_id="atp-three-2", sport="tennis", competition="atp_tour",
         a="Player A", b="Player B", market="match_winner",
         outcomes=[("Player A", 1.7, None), ("Player B", 4.0, None)])
    seed(db, now, event_id="mlb-three-3", sport="baseball", competition="mlb",
         a="Team A", b="Team B", market="moneyline",
         outcomes=[("Team A", 1.7, None), ("Team B", 4.0, None)])

    result = build_multi_sport_slips(db, now=now)

    assert result["possible_slips_by_leg_count"]["2"] == 0
    assert result["possible_slips_by_leg_count"]["3"] == 0
    assert result["slips"] == []
    assert result["slip_eligible_candidate_count"] == 0
    assert result["filters"]["legs_per_slip"] == [2, 3]
    assert all(slip["leg_count"] in (2, 3) for slip in result["slips"])


def test_combination_search_cap_is_global_across_two_and_three_leg_combinations(db, monkeypatch):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(db, now, event_id="cap-nba", sport="basketball", competition="nba",
         a="Boston", b="New York", market="moneyline",
         outcomes=[("Boston", 1.7, None), ("New York", 4.0, None)])
    seed(db, now, event_id="cap-atp", sport="tennis", competition="atp_tour",
         a="Player A", b="Player B", market="match_winner",
         outcomes=[("Player A", 1.7, None), ("Player B", 4.0, None)])
    seed(db, now, event_id="cap-mlb", sport="baseball", competition="mlb",
         a="Team A", b="Team B", market="moneyline",
         outcomes=[("Team A", 1.7, None), ("Team B", 4.0, None)])
    seed(db, now, event_id="cap-nhl", sport="ice_hockey", competition="nhl",
         a="Team C", b="Team D", market="moneyline",
         outcomes=[("Team C", 1.7, None), ("Team D", 4.0, None)])
    monkeypatch.setattr(slip_service, "MAX_COMBINATIONS", 1)
    original_candidate = slip_service._candidate

    def candidate_with_validated_model(*args, **kwargs):
        candidates = original_candidate(*args, **kwargs)
        items = candidates if isinstance(candidates, list) else [candidates]
        for candidate in items:
            if isinstance(candidate, dict):
                candidate.update({
                    "probability_source": "independent_model",
                    "model_probability": 0.50,
                    "model_price_edge": 0.03,
                    "model_version": "test_independent_elo",
                    "price_value_signal": "NO_CLEAR_CONSENSUS_EDGE",
                })
        return candidates

    monkeypatch.setattr(slip_service, "_candidate", candidate_with_validated_model)
    monkeypatch.setattr(
        slip_service, "get_validated_market_model",
        lambda model_version, sport, competition, market: {
            "status": "validated", "model_version": model_version,
            "sport": sport, "competition": competition, "market": market,
        },
    )

    result = slip_service.build_multi_sport_slips(db, now=now)

    assert result["combinations_evaluated"] == 1
    assert result["combination_search_truncated"] is True
    assert result["possible_slips_by_leg_count"]["2"] > 0
    assert result["possible_slips_by_leg_count"]["3"] == 0
    assert len(result["slips"]) <= 1
    assert all(slip["leg_count"] in (2, 3) for slip in result["slips"])




def test_reuses_fixture_across_different_slips_but_not_within_a_slip(db, monkeypatch):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    for event_id, sport, competition, a, b in (
        ("reuse-nba-a", "basketball", "nba", "Boston A", "New York A"),
        ("reuse-nba-b", "basketball", "nba", "Boston B", "New York B"),
        ("reuse-atp", "tennis", "atp_tour", "Player A", "Player B"),
    ):
        market = "moneyline" if sport == "basketball" else "match_winner"
        seed(
            db, now, event_id=event_id, sport=sport, competition=competition,
            a=a, b=b, market=market,
            outcomes=[(a, 1.7, None), (b, 4.0, None)],
        )

    original_candidate = slip_service._candidate

    def candidate_with_validated_model(*args, **kwargs):
        candidates = original_candidate(*args, **kwargs)
        items = candidates if isinstance(candidates, list) else [candidates]
        for candidate in items:
            if isinstance(candidate, dict):
                candidate.update({
                    "probability_source": "independent_model",
                    "model_probability": 0.60,
                    "model_price_edge": 0.03,
                    "model_version": "test_independent_elo",
                    "price_value_signal": "POSITIVE_MODEL_PRICE_EDGE",
                })
        return candidates

    monkeypatch.setattr(slip_service, "_candidate", candidate_with_validated_model)
    monkeypatch.setattr(
        slip_service, "get_validated_market_model",
        lambda model_version, sport, competition, market: {
            "status": "validated", "model_version": model_version,
            "sport": sport, "competition": competition, "market": market,
        },
    )

    result = build_multi_sport_slips(db, now=now)

    assert len(result["slips"]) >= 2
    event_sets = [{leg["event_id"] for leg in slip["legs"]} for slip in result["slips"]]
    assert any(left & right for index, left in enumerate(event_sets) for right in event_sets[index + 1:])
    assert all(len(event_set) == len(slip["legs"]) for event_set, slip in zip(event_sets, result["slips"]))
    assert result["filters"]["fixture_reuse_across_slips"] is True
    assert result["filters"]["distinct_fixtures_within_each_slip"] is True


def test_bookmaker_quotes_join_across_independent_providers_for_same_event(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    for provider, bookmaker in (("pinnfeed", "pinnacle"), ("moviodds", "bet365"), ("therundown", "DraftKings")):
        seed(
            db, now, event_id="shared-tennis-event", sport="tennis", competition="wta_tour",
            a="Player A", b="Player B", market="match_winner",
            outcomes=[("Player A", 1.8, None), ("Player B", 2.1, None)],
            provider=provider, bookmakers=(bookmaker,),
        )

    result = build_multi_sport_slips(db, now=now, sports=["tennis"])
    diagnostic = result["filters"]["candidate_diagnostics"]["tennis"]

    assert diagnostic["groups_meeting_bookmaker_count"] == 1
    assert diagnostic["groups_with_three_or_more_bookmakers"] == 1
    assert diagnostic["groups_with_three_or_more_complete_bookmakers"] == 1
    assert diagnostic["sample_multi_bookmaker_groups"][0]["complete_bookmaker_count"] == 3
    assert diagnostic["groups_producing_candidate"] == 1
    assert result["candidate_count"] == 2



def test_three_raw_bookmakers_require_complete_outcomes_from_each(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    for bookmaker in ("book_a", "book_b"):
        seed(
            db, now, event_id="three-books-incomplete", sport="basketball",
            competition="nba", a="Team A", b="Team B", market="moneyline",
            outcomes=[("Team A", 1.8, None), ("Team B", 2.1, None)],
            bookmakers=(bookmaker,),
        )
    seed(
        db, now, event_id="three-books-incomplete", sport="basketball",
        competition="nba", a="Team A", b="Team B", market="moneyline",
        outcomes=[("Team A", 1.9, None)], bookmakers=("book_c",),
    )

    result = build_multi_sport_slips(db, now=now, sports=["basketball"])
    diagnostic = result["filters"]["candidate_diagnostics"]["basketball"]
    sample = diagnostic["sample_multi_bookmaker_groups"][0]

    assert diagnostic["groups_with_three_or_more_bookmakers"] == 1
    assert diagnostic["groups_with_three_or_more_complete_bookmakers"] == 0
    assert sample["raw_bookmaker_count"] == 3
    assert sample["complete_bookmaker_count"] == 2
    assert sample["complete_bookmakers"] == ["book_a", "book_b"]
    assert result["candidate_pool"] == []


def test_lower_probability_side_is_retained_when_it_has_the_better_price_edge(db, monkeypatch):
    # Lower the probability floor only inside this test to isolate the
    # outcome-ranking behavior; production thresholds remain unchanged.
    monkeypatch.setattr(slip_service, "MIN_MARKET_PROBABILITY", 0.30)
    monkeypatch.setattr(slip_service, "MIN_SLIP_MARKET_PROBABILITY", 0.99)
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    event_id = "underdog-value-side"
    observed = now.isoformat()
    record_event(db, {
        "event_id": event_id, "competition_id": "nba", "sport": "basketball",
        "start_time": (now + timedelta(hours=5)).isoformat(),
        "home_or_player_a": "Favourite", "away_or_player_b": "Underdog",
        "status": "scheduled", "provider": "test", "source_observed_at": observed,
    })
    prices = {
        "book_a": [("Favourite", 1.70), ("Underdog", 2.20)],
        "book_b": [("Favourite", 1.65), ("Underdog", 2.80)],
        "book_c": [("Favourite", 1.65), ("Underdog", 2.80)],
    }
    for bookmaker, selections in prices.items():
        for selection, odds in selections:
            record_market_quote(db, {
                "event_id": event_id, "competition_id": "nba",
                "sport": "basketball", "market": "moneyline",
                "selection": selection, "odds": odds, "provider": "test",
                "bookmaker": bookmaker, "captured_at": observed,
            })

    result = build_multi_sport_slips(db, now=now, sports=["basketball"])
    underdog = next(
        item for item in result["candidate_pool"]
        if item["selection"] == "Underdog"
    )
    assert underdog["market_consensus_probability"] >= 0.30
    assert underdog["market_price_edge"] >= 0.02
    assert underdog["slip_eligible"] is False
    assert "no_validated_independent_model" in underdog["slip_exclusion_reasons"]


@pytest.mark.parametrize("min_bookmakers", [1, 2])
def test_callers_cannot_lower_global_bookmaker_minimum(db, min_bookmakers):
    with pytest.raises(ValueError, match="min_bookmakers must be at least 3"):
        build_multi_sport_slips(
            db,
            now=datetime(2026, 12, 9, 10, tzinfo=timezone.utc),
            min_bookmakers=min_bookmakers,
        )


def test_high_confidence_market_side_is_not_hidden_by_higher_edge_audit_side(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    for bookmaker in ("book_a", "book_b", "book_c"):
        seed(
            db, now, event_id="dc-confidence-fallback", sport="football",
            competition="eng_premier_league", a="Home", b="Away",
            market="1x2",
            outcomes=[
                ("Home", 2.2222222222, None),
                ("Draw", 2.8571428571, None),
                ("Away", 5.0, None),
            ],
            bookmakers=(bookmaker,),
        )
        seed(
            db, now, event_id="dc-confidence-fallback", sport="football",
            competition="eng_premier_league", a="Home", b="Away",
            market="double_chance",
            outcomes=[
                ("1X", 1.3, None),
                ("12", 1.7, None),
                ("X2", 1.9, None),
            ],
            bookmakers=(bookmaker,),
        )

    result = build_multi_sport_slips(db, now=now, sports=["football"])
    candidate = next(
        item for item in result["candidate_pool"]
        if item["market"] == "double_chance" and item["selection"] == "Home or Draw"
    )
    # All three double-chance sides are retained; independent probabilities
    # will decide which side can qualify after model validation.
    assert candidate["selection"] == "Home or Draw"
    assert candidate["market_consensus_probability"] >= 0.68
    assert candidate["market_price_edge"] >= 0.02
    assert candidate["slip_eligible"] is False
    assert "no_validated_independent_model" in candidate["slip_exclusion_reasons"]



def test_rejects_leg_odds_below_user_minimum_of_1_30(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    seed(
        db, now, event_id="low-price-nba", sport="basketball", competition="nba",
        a="Boston Celtics", b="New York Knicks", market="moneyline",
        outcomes=[("Boston Celtics", 1.29, None), ("New York Knicks", 4.0, None)],
    )

    result = build_multi_sport_slips(db, now=now, sports=["basketball"])

    assert result["filters"]["leg_odds_range"] == [1.30, 3.00]
    assert result["candidate_count"] == 0
    assert result["slips"] == []


def test_market_candidate_gets_odds_free_elo_probability_and_exact_validated_scope(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    for index in range(20):
        if index < 10:
            participant_a, participant_b = "Boston Celtics", f"Opponent {index}"
            score_a, score_b = 110, 90
        else:
            participant_a, participant_b = f"Opponent {index}", "New York Knicks"
            score_a, score_b = 110, 90
        start = now - timedelta(days=20 - index)
        record_event_result(db, {
            "event_id": f"history-{index}",
            "competition_id": "nba",
            "sport": "basketball",
            "provider": "espn",
            "provider_event_id": f"espn-{index}",
            "start_time": start.isoformat(),
            "participant_a": participant_a,
            "participant_b": participant_b,
            "score_a": score_a,
            "score_b": score_b,
            "outcome": "a",
            "match_method": "canonical_event_id",
            "observed_at": start.isoformat(),
            "source_url": "https://espn.example/scores",
        })

    seed(
        db, now, event_id="nba-upcoming-elo", sport="basketball",
        competition="nba", a="Boston Celtics", b="New York Knicks",
        market="moneyline",
        outcomes=[("Boston Celtics", 1.70, None), ("New York Knicks", 2.20, None)],
    )

    result = build_multi_sport_slips(db, now=now, sports=["basketball"])
    candidate = next(
        item for item in result["candidate_pool"]
        if item["event_id"] == "nba-upcoming-elo"
        and item["selection"] == "Boston Celtics"
    )

    assert candidate["model_prediction_status"] == "prediction_available"
    assert candidate["probability_source"] == "independent_model"
    assert candidate["model_version"] == "independent_elo_v1"
    assert 0 < candidate["model_probability"] < 1
    assert candidate["model_price_edge"] == pytest.approx(
        candidate["model_probability"] * candidate["odds"] - 1.0
    )
    assert candidate["model_validation_status"] == "validated"
    assert candidate["model_validation"]["sample_size"] == 369
    assert candidate["model_price_edge"] >= 0.02
    assert candidate["slip_eligible"] is True
    assert candidate["slip_exclusion_reasons"] == []


def test_football_totals_candidate_gets_odds_free_poisson_probability_but_stays_unvalidated(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    for index in range(20):
        if index < 10:
            participant_a, participant_b = "Home FC", f"Opponent {index}"
            score_a, score_b = 3, 1
        else:
            participant_a, participant_b = f"Opponent {index}", "Away FC"
            score_a, score_b = 2, 1
        start = now - timedelta(days=20 - index)
        record_event_result(db, {
            "event_id": f"football-history-{index}",
            "competition_id": "eng_premier_league",
            "sport": "football",
            "provider": "espn",
            "provider_event_id": f"espn-football-{index}",
            "start_time": start.isoformat(),
            "participant_a": participant_a,
            "participant_b": participant_b,
            "score_a": score_a,
            "score_b": score_b,
            "outcome": "a",
            "match_method": "canonical_event_id",
            "observed_at": start.isoformat(),
            "source_url": "https://espn.example/scores",
        })

    seed(
        db, now, event_id="epl-upcoming-totals", sport="football",
        competition="eng_premier_league", a="Home FC", b="Away FC",
        market="totals",
        outcomes=[("Over", 1.80, 2.5), ("Under", 2.00, 2.5)],
    )

    result = build_multi_sport_slips(db, now=now, sports=["football"])
    candidate = next(
        item for item in result["candidate_pool"]
        if item["event_id"] == "epl-upcoming-totals"
    )

    assert candidate["model_prediction_status"] == "prediction_available"
    assert candidate["probability_source"] == "independent_model"
    assert candidate["model_version"] == "football_poisson_totals_v1"
    assert candidate["model_historical_events"] == 20
    assert 0 < candidate["model_probability"] < 1
    assert candidate["model_price_edge"] == pytest.approx(
        candidate["model_probability"] * candidate["odds"] - 1.0
    )
    assert candidate["model_validation_status"] == "not_validated"
    assert candidate["slip_eligible"] is False
    assert "no_validated_independent_model" in candidate["slip_exclusion_reasons"]


def test_independent_model_can_surface_away_side_below_market_consensus_floor(db):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    for index in range(20):
        if index < 10:
            participant_a, participant_b = "Home FC", f"Opponent {index}"
            score_a, score_b = 0, 2
        else:
            participant_a, participant_b = f"Opponent {index}", "Away FC"
            score_a, score_b = 0, 2
        start = now - timedelta(days=20 - index)
        record_event_result(db, {
            "event_id": f"football-winner-history-{index}",
            "competition_id": "eng_premier_league",
            "sport": "football",
            "provider": "espn",
            "provider_event_id": f"espn-winner-{index}",
            "start_time": start.isoformat(),
            "participant_a": participant_a,
            "participant_b": participant_b,
            "score_a": score_a,
            "score_b": score_b,
            "outcome": "b",
            "match_method": "canonical_event_id",
            "observed_at": start.isoformat(),
            "source_url": "https://espn.example/scores",
        })

    seed(
        db, now, event_id="epl-model-away-value", sport="football",
        competition="eng_premier_league", a="Home FC", b="Away FC",
        market="1x2",
        outcomes=[("Home FC", 1.50, None), ("Draw", 2.50, None), ("Away FC", 2.80, None)],
    )

    result = build_multi_sport_slips(db, now=now, sports=["football"])
    away = next(
        item for item in result["candidate_pool"]
        if item["event_id"] == "epl-model-away-value"
        and item["selection"] == "Away FC"
    )

    assert away["market_consensus_probability"] < 0.40
    assert away["model_prediction_status"] == "prediction_available"
    assert away["probability_source"] == "independent_model"
    assert away["model_probability"] > 0.35
    assert away["model_price_edge"] > 0.02
    assert away["model_validation_status"] == "validated"
    assert away["slip_eligible"] is True
    assert away["slip_exclusion_reasons"] == []




def test_model_price_edge_floor_rejects_negative_or_insufficient_value():
    assert slip_service._model_price_edge_meets_floor(-0.25) is False
    assert slip_service._model_price_edge_meets_floor(0.0) is False
    assert slip_service._model_price_edge_meets_floor(0.0199) is False
    assert slip_service._model_price_edge_meets_floor(0.02) is True
    assert slip_service._model_price_edge_meets_floor(None) is False
    assert slip_service._model_price_edge_meets_floor(True) is False


def test_allows_two_football_1x2_legs_from_distinct_fixtures():
    legs = [
        {"sport": "football", "market": "1x2", "event_id": "fixture-a"},
        {"sport": "football", "market": "1x2", "event_id": "fixture-b"},
    ]
    assert slip_service._football_1x2_count(legs) == 2
    assert slip_service._within_football_1x2_slip_limit(legs) is True
    assert len({item["event_id"] for item in legs}) == 2


def test_rejects_three_football_1x2_legs():
    legs = [
        {"sport": "football", "market": "1x2", "event_id": f"fixture-{index}"}
        for index in range(3)
    ]
    assert slip_service._football_1x2_count(legs) == 3
    assert slip_service._within_football_1x2_slip_limit(legs) is False


def test_non_football_winner_legs_do_not_consume_football_1x2_cap():
    legs = [
        {"sport": "football", "market": "1x2", "event_id": "football-a"},
        {"sport": "football", "market": "1x2", "event_id": "football-b"},
        {"sport": "basketball", "market": "moneyline", "event_id": "basketball-c"},
    ]
    assert slip_service._within_football_1x2_slip_limit(legs) is True



def test_selection_evidence_alignment_flags_opposing_direction_without_gating():
    item = {
        "model_selection_key": "a",
        "model_recent_form_intelligence": {
            "signals": [
                {"type": "recent_form_advantage", "side": "b"},
                {"type": "underdog_recent_form_signal", "side": "b"},
            ]
        },
        "model_match_intelligence": {
            "signals": [
                {"type": "defensive_deterioration", "side": "b"},
                {"type": "rest_advantage", "side": "a"},
            ]
        },
    }

    result = slip_service._selection_evidence_alignment(item)

    assert result["status"] == "signals_conflict_with_selection"
    assert result["supporting_count"] == 1
    assert result["opposing_count"] == 3
    assert result["use"] == "diagnostic_only_no_selection_or_eligibility_effect"
    # The helper reports disagreement; it does not mutate the chosen outcome.
    assert item["model_selection_key"] == "a"


def test_selection_evidence_alignment_does_not_invent_direction_for_totals():
    item = {
        "model_selection_key": "over",
        "model_recent_form_intelligence": {
            "signals": [{"type": "recent_form_advantage", "side": "b"}]
        },
    }

    result = slip_service._selection_evidence_alignment(item)

    assert result["status"] == "not_assessed_for_non_participant_selection"
    assert result["supporting_count"] == 0
    assert result["opposing_count"] == 0


def test_selection_evidence_alignment_reports_no_signal_separately():
    result = slip_service._selection_evidence_alignment({
        "model_selection_key": "b",
        "model_recent_form_intelligence": {"signals": []},
        "model_match_intelligence": {"signals": []},
    })

    assert result["status"] == "no_directional_signals"



def test_selection_evidence_alignment_respects_adverse_and_informational_signal_polarity():
    item = {
        "model_selection_key": "a",
        "model_recent_form_intelligence": {
            "signals": [
                {"type": "recent_form_advantage", "side": "b"},
            ]
        },
        "model_match_intelligence": {
            "signals": [
                {"type": "short_rest_fatigue", "side": "b"},
                {"type": "travel_fatigue", "side": "a"},
                {"type": "performance_consistency", "side": "b"},
                {"type": "future_signal_type", "side": "a"},
            ]
        },
    }

    result = slip_service._selection_evidence_alignment(item)

    assert result["status"] == "signals_conflict_with_selection"
    assert result["supporting_count"] == 1
    assert result["opposing_count"] == 2
    assert result["informational_count"] == 1
    assert result["unclassified_count"] == 1
    assert result["informational_signal_types"] == [
        "match_intelligence:performance_consistency"
    ]
    assert result["unclassified_signal_types"] == [
        "match_intelligence:future_signal_type"
    ]


def test_allows_valid_same_sport_combinations_and_prioritizes_diversity_at_portfolio_level(db, monkeypatch):
    now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    for index in range(3):
        seed(
            db, now, event_id=f"nba-same-sport-{index}",
            sport="basketball", competition="nba",
            a=f"Team A {index}", b=f"Team B {index}",
            market="moneyline",
            outcomes=[(f"Team A {index}", 1.70, None), (f"Team B {index}", 4.00, None)],
        )

    original_candidate = slip_service._candidate

    def candidate_with_validated_model(*args, **kwargs):
        candidates = original_candidate(*args, **kwargs)
        items = candidates if isinstance(candidates, list) else [candidates]
        for candidate in items:
            if isinstance(candidate, dict):
                candidate.update({
                    "probability_source": "independent_model",
                    "model_probability": 0.60,
                    "model_price_edge": 0.03,
                    "model_version": "test_independent_elo",
                    "price_value_signal": "POSITIVE_MODEL_PRICE_EDGE",
                })
        return candidates

    monkeypatch.setattr(slip_service, "_candidate", candidate_with_validated_model)
    monkeypatch.setattr(
        slip_service, "get_validated_market_model",
        lambda model_version, sport, competition, market: {
            "status": "validated", "model_version": model_version,
            "sport": sport, "competition": competition, "market": market,
        },
    )

    result = build_multi_sport_slips(db, now=now)

    assert result["slip_eligible_candidate_count"] == 3
    assert result["eligible_slip_count"] == 4
    assert result["possible_slips_by_leg_count"] == {"2": 3, "3": 1}
    assert result["combination_diagnostics"]["same_sport_combinations_allowed"] == 4
    assert result["combination_diagnostics"]["rejected_combinations"] == {
        "same_event": 0,
        "football_1x2_limit": 0,
        "combined_odds_out_of_range": 0,
    }
    assert result["filters"]["within_slip_sport_diversity_required"] is False
    assert result["filters"]["same_sport_slips_allowed"] is True
    assert all(slip["sports"] == ["basketball"] for slip in result["slips"])
    assert all(len({leg["event_id"] for leg in slip["legs"]}) == len(slip["legs"]) for slip in result["slips"])
