from bad_day_detector import assess_bad_day


def test_no_fixtures_is_unknown():
    result = assess_bad_day([], [])
    assert result["classification"] == "UNKNOWN"


def test_clean_complete_landscape_is_good():
    fixtures = [{"home": "A"}, {"home": "B"}]
    picks = [
        {"risk": {"level": "none"}, "drawrisk": {"level": "low"},
         "challenger": {"agrees": True}, "odds": (2.0, 3.0, 4.0)},
        {"risk": {"level": "none"}, "drawrisk": {"level": "low"},
         "challenger": {"agrees": True}, "odds": (2.0, 3.0, 4.0)},
    ]
    result = assess_bad_day(fixtures, picks)
    assert result["classification"] == "GOOD"


def test_multiple_high_risks_make_day_bad():
    fixtures = [{"home": "A"}, {"home": "B"}, {"home": "C"}, {"home": "D"}]
    picks = [
        {"risk": {"level": "high"}, "drawrisk": {"level": "low"},
         "challenger": {"agrees": True}, "odds": (2.0, 3.0, 4.0)},
        {"risk": {"level": "none"}, "drawrisk": {"level": "high"},
         "challenger": {"agrees": True}, "odds": (2.0, 3.0, 4.0)},
        {"risk": {"level": "none"}, "drawrisk": {"level": "low"},
         "challenger": {"agrees": True}, "odds": (2.0, 3.0, 4.0)},
        {"risk": {"level": "none"}, "drawrisk": {"level": "low"},
         "challenger": {"agrees": True}, "odds": (2.0, 3.0, 4.0)},
    ]
    result = assess_bad_day(fixtures, picks)
    assert result["classification"] == "BAD"


def test_incomplete_or_warned_landscape_is_mixed():
    result = assess_bad_day(
        [{"home": "A"}, {"home": "B"}],
        [{"risk": {"level": "none"}, "drawrisk": {"level": "low"},
          "challenger": {"agrees": True}, "odds": None}],
        warnings=["One league history is stale"],
    )
    assert result["classification"] == "MIXED"
    assert result["evidence"]["unanalysed"] == 1


def test_multiple_trap_rated_picks_make_day_bad():
    fixtures = [{"home": "A"}, {"home": "B"}, {"home": "C"}, {"home": "D"}]
    picks = [
        {"risk": {"level": "none"}, "drawrisk": {"level": "low"},
         "challenger": {"agrees": True}, "odds": (2.0, 3.0, 4.0),
         "trap": {"level": "TRAP"}},
        {"risk": {"level": "none"}, "drawrisk": {"level": "low"},
         "challenger": {"agrees": True}, "odds": (2.0, 3.0, 4.0),
         "trap": {"level": "TRAP"}},
        {"risk": {"level": "none"}, "drawrisk": {"level": "low"},
         "challenger": {"agrees": True}, "odds": (2.0, 3.0, 4.0),
         "trap": {"level": "CLEAR"}},
        {"risk": {"level": "none"}, "drawrisk": {"level": "low"},
         "challenger": {"agrees": True}, "odds": (2.0, 3.0, 4.0),
         "trap": {"level": "CLEAR"}},
    ]
    result = assess_bad_day(fixtures, picks)
    assert result["classification"] == "BAD"
    assert result["evidence"]["trap_rated"] == 2
