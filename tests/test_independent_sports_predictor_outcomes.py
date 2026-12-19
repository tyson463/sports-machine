import independent_sports_predictor as predictor


def _history(sport, competition, count=25):
    rows = []
    for index in range(count):
        score_a, score_b = ((3, 1) if index % 2 else (1, 2))
        rows.append({
            "event_id": f"result-{index}", "sport": sport,
            "competition_id": competition,
            "start_time": f"2026-11-{(index % 28) + 1:02d}T12:00:00Z",
            "participant_a": "A", "participant_b": "B",
            "score_a": score_a, "score_b": score_b,
        })
    return rows


def test_basketball_prediction_has_no_draw_class(monkeypatch):
    monkeypatch.setattr(predictor, "MIN_COMPETITION_RESULTS", 1)
    event = {
        "event_id": "upcoming", "sport": "basketball", "competition_id": "nba",
        "start_time": "2026-12-01T12:00:00Z",
        "participant_a": "A", "participant_b": "B",
    }
    result = predictor.predict_event(event, _history("basketball", "nba"), min_team_matches=1)
    assert result["status"] == "prediction_available"
    assert set(result["probabilities"]) == {"participant_a", "participant_b"}
    assert abs(sum(result["probabilities"].values()) - 1.0) < 1e-6


def test_football_prediction_retains_draw_class(monkeypatch):
    monkeypatch.setattr(predictor, "MIN_COMPETITION_RESULTS", 1)
    event = {
        "event_id": "upcoming", "sport": "football", "competition_id": "eng_premier_league",
        "start_time": "2026-12-01T12:00:00Z",
        "participant_a": "A", "participant_b": "B",
    }
    history = _history("football", "eng_premier_league")
    history[0] = dict(history[0], score_a=1, score_b=1)
    result = predictor.predict_event(event, history, min_team_matches=1)
    assert result["status"] == "prediction_available"
    assert set(result["probabilities"]) == {"participant_a", "draw", "participant_b"}
    assert abs(sum(result["probabilities"].values()) - 1.0) < 1e-6



def test_predictor_matches_historical_team_aliases(monkeypatch):
    monkeypatch.setattr(predictor, "MIN_COMPETITION_RESULTS", 1)
    history = _history("football", "eng_premier_league")
    history = [
        dict(row, participant_a="Tottenham Hotspur", participant_b="Arsenal FC")
        for row in history
    ]
    event = {
        "event_id": "alias-upcoming",
        "sport": "football",
        "competition_id": "eng_premier_league",
        "start_time": "2026-12-01T12:00:00Z",
        "participant_a": "Tottenham",
        "participant_b": "Arsenal",
    }
    result = predictor.predict_event(event, history, min_team_matches=1)
    assert result["status"] == "prediction_available"
    assert result["participant_a_matches"] == 25
    assert result["participant_b_matches"] == 25
