from fastapi.testclient import TestClient

import main


client = TestClient(main.app)


class FakeConnection:
    def close(self):
        self.closed = True


def test_validation_endpoint_loads_only_requested_competitions(monkeypatch):
    captured = {}

    monkeypatch.setattr(main, "connect_sports_market_db", lambda: FakeConnection())
    monkeypatch.setattr(main, "result_coverage_report", lambda _connection: {
        "by_sport_competition_provider": [
            {"sport": "basketball", "competition_id": "nba", "provider": "espn"},
            {"sport": "tennis", "competition_id": "atp_tour", "provider": "espn"},
        ]
    })

    def load(_connection, competitions, limit_per_competition):
        captured["competitions"] = competitions
        captured["limit"] = limit_per_competition
        return [{"event_id": "past-1"}]

    monkeypatch.setattr(main, "list_event_results_for_competitions", load)
    monkeypatch.setattr(main, "evaluate_walk_forward", lambda rows: {
        "status": "completed", "method": "strict_chronological_walk_forward",
        "odds_used": False, "by_sport": {}, "events_considered": len(rows),
    })

    response = client.get(
        "/sports/predictions/validation",
        params={"sport": "basketball", "limit_per_competition": 500},
    )
    assert response.status_code == 200
    assert captured["competitions"] == {("basketball", "nba")}
    assert captured["limit"] == 500
    assert response.json()["results_loaded"] == 1
    assert response.json()["validation_scope"] == "stored_completed_results_only"


def test_validation_endpoint_rejects_unknown_competition():
    response = client.get(
        "/sports/predictions/validation",
        params={"competition_id": "not_a_real_competition"},
    )
    assert response.status_code == 422


def test_validation_endpoint_can_skip_repeated_football_totals(monkeypatch):
    calls = {"totals": 0}
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: FakeConnection())
    monkeypatch.setattr(main, "result_coverage_report", lambda _connection: {
        "by_sport_competition_provider": [
            {"sport": "basketball", "competition_id": "nba", "provider": "espn"},
        ]
    })
    monkeypatch.setattr(
        main, "list_event_results_for_competitions",
        lambda _connection, _competitions, limit_per_competition: [{"event_id": "past-1"}],
    )
    monkeypatch.setattr(main, "evaluate_walk_forward", lambda rows: {
        "status": "completed", "method": "strict_chronological_walk_forward",
        "odds_used": False, "by_sport": {}, "events_considered": len(rows),
    })

    def evaluate_totals(*args, **kwargs):
        calls["totals"] += 1
        return {line: {"samples": 0} for line in (0.5, 1.5, 2.5, 3.5, 4.5)}

    monkeypatch.setattr(main, "evaluate_football_totals_walk_forward_many", evaluate_totals)
    response = client.get(
        "/sports/predictions/validation",
        params={"sport": "basketball", "include_football_totals": "false"},
    )
    assert response.status_code == 200
    assert calls["totals"] == 0
    assert response.json()["football_totals_by_line"] == {}
    assert response.json()["football_totals_over_2_5"] is None
