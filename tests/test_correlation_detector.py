from correlation_detector import assess_correlation


def leg(team, league="E0", flags=None, key=None):
    return {
        "team": team, "league": league,
        "flags": flags or [], "key": key or (team, "opponent"),
    }


def test_three_from_same_league_is_high_correlation():
    result = assess_correlation([leg("A"), leg("B"), leg("C")])
    assert result["level"] == "high"


def test_two_from_same_league_is_caution():
    result = assess_correlation([leg("A"), leg("B")])
    assert result["level"] == "caution"


def test_shared_risk_flag_is_high_correlation():
    result = assess_correlation([
        leg("A", flags=["high draw risk"]),
        leg("B", flags=["high draw risk"]),
    ])
    assert result["level"] == "high"


def test_distinct_leagues_without_shared_flags_are_clear():
    result = assess_correlation([leg("A", "E0"), leg("B", "D1")])
    assert result["level"] == "none"
