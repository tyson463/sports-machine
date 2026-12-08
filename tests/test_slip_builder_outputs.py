from slip_builder import build_slips


def approved_row(index, league=None, odds=1.6):
    return {
        "match_date": "2026-12-09",
        "league": league or f"L{index}",
        "home": f"Home{index}",
        "away": f"Away{index}",
        "pick": "home",
        "win_approved": "yes",
        "odds_home": str(odds),
        "blend_prob": "0.75",
        "draw_risk": "low",
        "risk_level": "none",
        "challenger_agrees": "yes",
        "day_status": "GOOD",
    }


def test_builds_odds_target_and_exact_ten_groups():
    slips = build_slips([approved_row(i) for i in range(12)], "2026-12-08")
    odds = [slip for slip in slips if slip["type"] == "odds_target"]
    exact = [slip for slip in slips if slip["type"] == "exact_ten"]

    assert len(odds) == 10
    assert all(2.50 <= slip["odds"] <= 3.00 for slip in odds)
    assert all(2 <= len(slip["legs"]) <= 5 for slip in odds)
    assert len(exact) == 10
    assert all(len(slip["legs"]) == 10 for slip in exact)


def test_bad_or_unknown_day_blocks_both_slip_groups():
    rows = [approved_row(i) for i in range(12)]
    rows[0]["day_status"] = "BAD"
    assert build_slips(rows, "2026-12-08") == []


def test_past_fixtures_are_not_selected():
    rows = [approved_row(i) for i in range(12)]
    for row in rows:
        row["match_date"] = "2026-12-07"
    assert build_slips(rows, "2026-12-08") == []


def test_no_forced_exact_ten_when_fewer_than_ten_qualify():
    slips = build_slips([approved_row(i) for i in range(8)], "2026-12-08")
    assert not any(slip["type"] == "exact_ten" for slip in slips)


def test_trap_rated_selections_are_not_used():
    rows = [approved_row(i) for i in range(12)]
    rows[0]["trap_level"] = "TRAP"
    slips = build_slips(rows, "2026-12-08")
    assert all(
        all(leg["team"] != "Home0" for leg in slip["legs"])
        for slip in slips
    )
