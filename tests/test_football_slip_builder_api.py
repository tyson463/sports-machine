from fastapi.testclient import TestClient

from main import app


def approved_row(index, day_status="GOOD"):
    return {
        "match_date": "2026-12-09",
        "league": f"League {index}",
        "home": f"Home {index}",
        "away": f"Away {index}",
        "pick": "home",
        "confidence": "high",
        "market_pick": "home",
        "blend_pick": "home",
        "win_approved": "yes",
        "odds_home": "1.60",
        "blend_prob": "0.75",
        "draw_risk": "low",
        "risk_level": "none",
        "challenger_agrees": "yes",
        "day_status": day_status,
    }


client = TestClient(app)


def test_football_slip_builder_returns_complete_proposals():
    response = client.post(
        "/slips/football/build",
        json={"today": "2026-12-08", "picks": [approved_row(i) for i in range(12)]},
    )
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "proposed"
    assert 0 < result["counts"]["odds_target"]["generated"] <= 10
    assert result["counts"]["exact_ten"]["generated"] == 0
    assert result["counts"]["exact_ten"]["enabled"] is False
    assert all(slip["approval_required"] for slip in result["slips"])
    assert all(not slip["automated_bet_placement"] for slip in result["slips"])
    assert all(slip["probability_status"] == "experimental_unvalidated_estimate" for slip in result["slips"])
    assert all(slip["leg_count"] <= 5 for slip in result["slips"])


def test_football_slip_builder_never_forces_bad_day_slips():
    rows = [approved_row(i) for i in range(12)]
    rows[0]["day_status"] = "BAD"
    response = client.post(
        "/slips/football/build",
        json={"today": "2026-12-08", "picks": rows},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "no_qualifying_slips"
    assert response.json()["slips"] == []


def test_football_slip_builder_requires_pick_rows():
    response = client.post("/slips/football/build", json={"picks": "not-a-list"})
    assert response.status_code == 422


def test_api_rechecks_strict_win_mode_not_only_caller_approval_flag():
    rows = [approved_row(i) for i in range(12)]
    rows[0]["confidence"] = "medium"
    response = client.post("/slips/football/build", json={"today": "2026-12-08", "picks": rows})
    assert response.status_code == 200
    assert all("Home 0" not in " ".join(leg["label"] for leg in slip["legs"]) for slip in response.json()["slips"])
