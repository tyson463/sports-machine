from trap_detector import assess_trap


def test_multiple_independent_warnings_create_trap():
    result = assess_trap(
        risk={"level": "high"},
        draw_risk={"level": "high"},
        challenger={"agrees": False},
        value={"available": True, "ev": -0.1},
        market_available=True,
    )
    assert result["level"] == "TRAP"
    assert result["score"] == 75


def test_one_warning_is_caution_not_automatic_trap():
    result = assess_trap(
        risk={"level": "caution"},
        draw_risk={"level": "low"},
        challenger={"agrees": True},
        value={"available": True, "ev": 0.1},
        market_available=True,
    )
    assert result["level"] == "CLEAR" or result["level"] == "CAUTION"


def test_missing_market_data_adds_explicit_warning():
    result = assess_trap(
        risk={"level": "none"},
        draw_risk={"level": "low"},
        challenger={"agrees": True},
        value={"available": False},
        market_available=False,
    )
    assert "Bookmaker market data unavailable" in result["flags"]


def test_no_evidence_is_unknown():
    result = assess_trap()
    assert result["level"] == "UNKNOWN"


def test_challenger_disagreement_is_counted():
    result = assess_trap(challenger={"agrees": False}, market_available=True)
    assert result["score"] == 20
    assert "Independent challenger disagrees" in result["flags"]
