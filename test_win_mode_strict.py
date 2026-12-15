from win_mode import evaluate_win_mode


def test_strict_mode_rejects_medium_confidence_even_if_market_blend_is_strong():
    result = evaluate_win_mode(
        "home", "medium", market="home", blend_pick="home",
        blend_prob=0.82, strict=True,
    )
    assert result["approved"] is False
    assert "high model confidence" in result["reason"]


def test_strict_mode_approves_high_confidence_with_agreement_and_threshold():
    result = evaluate_win_mode(
        "away", "high", market="away", blend_pick="away",
        blend_prob=0.70, strict=True,
    )
    assert result["approved"] is True
    assert result["selection"] == "away"


def test_strict_mode_rejects_market_disagreement():
    result = evaluate_win_mode(
        "home", "high", market="away", blend_pick="home",
        blend_prob=0.80, strict=True,
    )
    assert result["approved"] is False


def test_strict_mode_rejects_invalid_probability():
    result = evaluate_win_mode(
        "home", "high", market="home", blend_pick="home",
        blend_prob=1.2, strict=True,
    )
    assert result["approved"] is False


def test_non_strict_mode_preserves_medium_confidence_candidates():
    result = evaluate_win_mode("home", "medium")
    assert result["approved"] is True
