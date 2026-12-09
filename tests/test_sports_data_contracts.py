import pytest

from sports_data_contracts import (
    validate_competition_mapping,
    validate_event_payload,
    validate_market_quote,
)


def test_valid_competition_mapping_is_normalized_without_credentials():
    result = validate_competition_mapping({
        "competition_id": "nba",
        "provider": "example-feed",
        "external_competition_id": "basketball_nba",
        "sport": "basketball",
        "markets": ["moneyline", "spread"],
        "api_key": "must-not-be-copied",
    })
    assert result["status"] == "mapping_valid"
    assert result["markets"] == ["moneyline", "spread"]
    assert "api_key" not in result
    assert result["credentials_included"] is False


def test_mapping_rejects_wrong_sport_and_cross_sport_market():
    base = {
        "competition_id": "nba",
        "provider": "feed",
        "external_competition_id": "nba",
        "sport": "football",
        "markets": ["1x2"],
    }
    with pytest.raises(ValueError, match="does not match"):
        validate_competition_mapping(base)
    base["sport"] = "basketball"
    base["markets"] = ["both_teams_to_score"]
    with pytest.raises(ValueError, match="not supported"):
        validate_competition_mapping(base)


def test_event_payload_requires_timezone_and_matching_sport():
    event = {
        "event_id": "evt-1",
        "competition_id": "nba",
        "sport": "basketball",
        "start_time": "2026-12-09T19:00:00+03:00",
        "home_or_player_a": "Team A",
        "away_or_player_b": "Team B",
        "status": "scheduled",
    }
    result = validate_event_payload(event)
    assert result["participant_a"] == "Team A"
    assert result["status"] == "scheduled"
    event["start_time"] = "2026-12-09T19:00:00"
    with pytest.raises(ValueError, match="timezone"):
        validate_event_payload(event)
    event["start_time"] = "2026-12-09T19:00:00Z"
    event["sport"] = "football"
    with pytest.raises(ValueError, match="does not match"):
        validate_event_payload(event)


def test_event_rejects_duplicate_participants_and_invalid_status():
    event = {
        "event_id": "evt-1",
        "competition_id": "eng_premier_league",
        "sport": "football",
        "start_time": "2026-12-09T19:00:00Z",
        "home_or_player_a": "Same",
        "away_or_player_b": "same",
        "status": "scheduled",
    }
    with pytest.raises(ValueError, match="different"):
        validate_event_payload(event)
    event["away_or_player_b"] = "Other"
    event["status"] = "maybe"
    with pytest.raises(ValueError, match="status"):
        validate_event_payload(event)


def test_market_quote_validates_sport_market_odds_and_timestamp():
    quote = {
        "event_id": "evt-1",
        "competition_id": "nba",
        "sport": "basketball",
        "market": "spread",
        "selection": "Team A -3.5",
        "odds": "1.91",
        "provider": "example-feed",
        "captured_at": "2026-12-08T15:00:00Z",
    }
    result = validate_market_quote(quote)
    assert result["odds"] == 1.91
    assert result["status"] == "structurally_valid"
    quote["market"] = "both_teams_to_score"
    with pytest.raises(ValueError, match="not supported"):
        validate_market_quote(quote)
    quote["market"] = "spread"
    quote["odds"] = float("nan")
    with pytest.raises(ValueError, match="finite"):
        validate_market_quote(quote)
    quote["odds"] = 1.9
    quote["captured_at"] = "2026-12-08T15:00:00"
    with pytest.raises(ValueError, match="timezone"):
        validate_market_quote(quote)


def test_unknown_competitions_are_rejected():
    with pytest.raises(ValueError, match="unknown"):
        validate_competition_mapping({
            "competition_id": "not-a-league",
            "provider": "feed",
            "external_competition_id": "x",
            "sport": "football",
            "markets": ["1x2"],
        })


def test_normalized_event_can_be_validated_again_without_losing_metadata():
    event = {
        "event_id": "evt-normalized",
        "competition_id": "nba",
        "sport": "basketball",
        "start_time": "2026-12-09T19:00:00Z",
        "home_or_player_a": "Team A",
        "away_or_player_b": "Team B",
        "status": "scheduled",
        "provider": "feed",
        "source_observed_at": "2026-12-08T15:00:00Z",
        "provider_tournament_name": "NBA",
        "provider_category_name": "USA",
    }
    normalized = validate_event_payload(event)
    normalized_again = validate_event_payload(normalized)
    assert normalized_again == normalized
    assert normalized["provider_tournament_name"] == "NBA"
    assert normalized["provider_category_name"] == "USA"


@pytest.mark.parametrize("field", ["event_id", "competition_id", "sport", "status"])
def test_event_contract_rejects_null_required_identifiers(field):
    event = {
        "event_id": "evt-null",
        "competition_id": "nba",
        "sport": "basketball",
        "start_time": "2026-12-09T19:00:00Z",
        "home_or_player_a": "Team A",
        "away_or_player_b": "Team B",
        "status": "scheduled",
    }
    event[field] = None
    with pytest.raises(ValueError, match="must be strings"):
        validate_event_payload(event)


def test_event_contract_rejects_non_string_participants():
    event = {
        "event_id": "evt-null-side",
        "competition_id": "nba",
        "sport": "basketball",
        "start_time": "2026-12-09T19:00:00Z",
        "home_or_player_a": None,
        "away_or_player_b": "Team B",
        "status": "scheduled",
    }
    with pytest.raises(ValueError, match="participants must be strings"):
        validate_event_payload(event)


def test_quote_contract_rejects_null_required_identifiers():
    quote = {
        "event_id": "evt-null",
        "competition_id": "nba",
        "sport": "basketball",
        "market": "moneyline",
        "selection": "Team A",
        "odds": 1.8,
        "provider": "feed",
        "captured_at": "2026-12-08T16:00:00Z",
    }
    quote["selection"] = None
    with pytest.raises(ValueError, match="must be strings"):
        validate_market_quote(quote)


def test_quote_contract_validates_optional_line_point():
    quote = {
        "event_id": "evt-point",
        "competition_id": "nba",
        "sport": "basketball",
        "market": "spread",
        "selection": "Team A",
        "odds": 1.8,
        "provider": "feed",
        "bookmaker": "book-a",
        "point": -3.5,
        "captured_at": "2026-12-08T16:00:00Z",
    }
    normalized = validate_market_quote(quote)
    assert normalized["bookmaker"] == "book-a"
    assert normalized["point"] == -3.5
    quote["point"] = float("inf")
    with pytest.raises(ValueError, match="finite"):
        validate_market_quote(quote)
