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
