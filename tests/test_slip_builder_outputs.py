from slip_builder import build_slips


def approved_row(index, league=None, odds=1.6):
    return {
        "match_date": "2026-12-09",
        "league": league or f"L{index}",
        "home": f"Home{index}",
        "away": f"Away{index}",
        "pick": "home",
        "confidence": "high",
        "market_pick": "home",
        "blend_pick": "home",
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
    assert len(odds) <= 10
    assert all(2.50 <= slip["odds"] <= 3.00 for slip in odds)
    assert all(2 <= len(slip["legs"]) <= 5 for slip in odds)
    assert all(slip["type"] != "exact_ten" for slip in slips)
    uses = {}
    for slip in slips:
        for leg in slip["legs"]:
            uses[leg["key"]] = uses.get(leg["key"], 0) + 1
    assert all(count <= 2 for count in uses.values())


def test_bad_or_unknown_day_blocks_both_slip_groups():
    rows = [approved_row(i) for i in range(12)]
    rows[0]["day_status"] = "BAD"
    assert build_slips(rows, "2026-12-08") == []


def test_past_fixtures_are_not_selected():
    rows = [approved_row(i) for i in range(12)]
    for row in rows:
        row["match_date"] = "2026-12-07"
    assert build_slips(rows, "2026-12-08") == []


def test_long_exact_ten_accumulators_are_disabled():
    slips = build_slips([approved_row(i) for i in range(20)], "2026-12-08")
    assert all(slip["type"] != "exact_ten" for slip in slips)


def test_three_selections_from_one_league_are_rejected():
    rows = [approved_row(i, league="Premier League") for i in range(6)]
    slips = build_slips(rows, "2026-12-08")
    assert all(
        sum(1 for leg in slip["legs"] if leg["league"] == "Premier League") <= 2
        for slip in slips
    )


def test_trap_rated_selections_are_not_used():
    rows = [approved_row(i) for i in range(12)]
    rows[0]["trap_level"] = "TRAP"
    slips = build_slips(rows, "2026-12-08")
    assert all(
        all(leg["team"] != "Home0" for leg in slip["legs"])
        for slip in slips
    )


def test_builder_rechecks_strict_gate_and_rejects_medium_confidence():
    rows = [approved_row(i) for i in range(12)]
    rows[0]["confidence"] = "medium"
    slips = build_slips(rows, "2026-12-08")
    assert all(all(leg["team"] != "Home0" for leg in slip["legs"]) for slip in slips)


def test_builder_rejects_market_or_blend_disagreement_even_if_flag_says_yes():
    rows = [approved_row(i) for i in range(12)]
    rows[0]["market_pick"] = "away"
    rows[1]["blend_pick"] = "away"
    slips = build_slips(rows, "2026-12-08")
    assert all(all(leg["team"] not in {"Home0", "Home1"} for leg in slip["legs"]) for slip in slips)
