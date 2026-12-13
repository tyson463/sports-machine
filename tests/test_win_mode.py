from win_mode import evaluate_win_mode


def test_home_win_approved():
    result = evaluate_win_mode("home", "high")
    assert result["approved"] is True
    assert result["selection"] == "home"


def test_away_win_approved():
    result = evaluate_win_mode("away", "medium")
    assert result["approved"] is True
    assert result["selection"] == "away"


def test_draw_rejected():
    result = evaluate_win_mode("draw", "high")
    assert result["approved"] is False
    assert result["selection"] is None


def test_low_confidence_rejected():
    result = evaluate_win_mode("home", "low")
    assert result["approved"] is False
    assert result["selection"] is None


from win_mode import evaluate_daily_win_mission


def test_daily_mission_counts_only_settled_wins():
    result = evaluate_daily_win_mission([
        {"slip_id": "a", "status": "won"},
        {"slip_id": "b", "status": "lost"},
        {"slip_id": "c", "status": "pending"},
        {"slip_id": "d", "status": "void"},
    ])
    assert result["daily_winning_slips"] if "daily_winning_slips" in result else result["winning_slips"] == 1
    assert result["target_met"] is False
    assert result["target_remaining"] == 9
    assert result["settled_slips"] == 2
    assert result["performance_status"] == "IN_PROGRESS"


def test_daily_mission_reaches_target_only_with_ten_settled_wins():
    result = evaluate_daily_win_mission(
        [{"slip_id": str(index), "status": "won"} for index in range(10)]
    )
    assert result["target_met"] is True
    assert result["performance_status"] == "TARGET_MET"
    assert result["target_remaining"] == 0


def test_daily_mission_does_not_count_duplicate_slip_ids_twice():
    result = evaluate_daily_win_mission([
        {"slip_id": "same", "status": "won"},
        {"slip_id": "same", "status": "won"},
    ])
    assert result["winning_slips"] == 1
    assert result["invalid_or_duplicate_records"] == 1


def test_daily_mission_rejects_invalid_target():
    import pytest
    with pytest.raises(ValueError, match="positive integer"):
        evaluate_daily_win_mission([], target=0)
