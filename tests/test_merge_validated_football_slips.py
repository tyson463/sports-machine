from merge_validated_football_slips import merge_proposals


def _leg(event_id, home, away):
    return {
        "event_id": event_id,
        "sport": "football",
        "sport_name": "Football",
        "competition_id": "eng_premier_league",
        "competition": "Premier League",
        "participant_a": home,
        "participant_b": away,
        "kickoff": "2026-12-21T15:00:00Z",
        "market": "1x2",
        "selection": home,
        "odds": 1.8,
        "price_checked_at": "2026-12-20T12:00:00Z",
        "probability_source": "independent_model",
        "model_probability": 0.62,
        "model_version": "independent_elo_v1",
    }


def _slip(number, first, second):
    return {
        "slip_number": number,
        "leg_count": 2,
        "legs": [first, second],
        "combined_odds": 3.24,
    }


def test_merges_exact_scope_validated_football_slips_into_unified_feed():
    football_slip = _slip(
        1,
        _leg("f1", "Arsenal", "Chelsea"),
        _leg("f2", "Liverpool", "Everton"),
    )
    result = merge_proposals(
        {"status": "no_qualifying_slips", "slips": [], "candidate_pool": []},
        {"slips": [football_slip], "candidate_pool": [{"event_id": "f1"}]},
        generated_at="2026-12-20T12:00:00Z",
    )

    assert result["slips"] == [football_slip]
    assert result["eligible_slip_count"] == 1
    assert result["football_slips_merged_count"] == 1
    assert result["football_slips_rejected_unvalidated_count"] == 0
    assert result["candidate_count"] == 1


def test_rejects_football_slips_without_registered_independent_model():
    slip = _slip(
        1,
        _leg("f1", "Arsenal", "Chelsea"),
        _leg("f2", "Liverpool", "Everton"),
    )
    slip["legs"][0]["model_version"] = "unregistered_model"

    result = merge_proposals(
        {"slips": [], "candidate_pool": []},
        {"slips": [slip], "candidate_pool": []},
    )

    assert result["slips"] == []
    assert result["football_slips_merged_count"] == 0
    assert result["football_slips_rejected_unvalidated_count"] == 1


def test_deduplicates_same_fixtures_across_football_and_multi_sport_streams():
    multi_slip = _slip(
        1,
        _leg("provider-a-1", "Arsenal", "Chelsea"),
        _leg("provider-a-2", "Liverpool", "Everton"),
    )
    football_slip = _slip(
        2,
        _leg("provider-b-1", "Arsenal", "Chelsea"),
        _leg("provider-b-2", "Liverpool", "Everton"),
    )

    result = merge_proposals(
        {"slips": [multi_slip], "candidate_pool": []},
        {"slips": [football_slip], "candidate_pool": []},
    )

    assert result["slips"] == [multi_slip]
    assert result["football_slips_duplicate_count"] == 1


def test_preserves_existing_multisport_slips_when_football_feed_is_empty():
    existing = _slip(
        1,
        _leg("f1", "Arsenal", "Chelsea"),
        _leg("f2", "Liverpool", "Everton"),
    )

    result = merge_proposals(
        {"slips": [existing], "candidate_pool": [{"event_id": "f1"}]},
        {"slips": [], "candidate_pool": []},
    )

    assert result["slips"] == [existing]
    assert result["candidate_count"] == 1
    assert result["football_slips_merged_count"] == 0
