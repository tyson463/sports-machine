from fastapi.testclient import TestClient

import main


def test_football_automatic_route_uses_validated_independent_builder(monkeypatch):
    calls = []
    class Connection:
        def close(self):
            pass

    def fake_builder(connection, **kwargs):
        calls.append(kwargs)
        return {
            "status": "no_qualifying_slips",
            "candidate_count": 0,
            "eligible_slip_count": 0,
            "candidate_pool": [],
            "slips": [],
        }

    def legacy_builder(*args, **kwargs):
        raise AssertionError("Legacy bookmaker-consensus builder must not be used")

    monkeypatch.setattr(main, "connect_sports_market_db", lambda: Connection())
    monkeypatch.setattr(main, "build_multi_sport_slips", fake_builder)
    monkeypatch.setattr(main, "build_automatic_football_slips", legacy_builder)

    response = TestClient(main.app).get(
        "/slips/football/automatic",
        params={
            "max_quote_age_minutes": 12,
            "horizon_hours": 48,
            "min_bookmakers": 3,
            "min_combined_odds": 2.5,
            "max_combined_odds": 15,
        },
    )

    assert response.status_code == 200
    assert calls == [{
        "max_quote_age_minutes": 12,
        "horizon_hours": 48,
        "min_bookmakers": 3,
        "min_combined_odds": 2.5,
        "max_combined_odds": 15.0,
        "sports": ["football"],
        "allowed_markets": ["1x2"],
    }]
