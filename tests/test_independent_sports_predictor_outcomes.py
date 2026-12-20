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


def test_recent_form_hidden_signal_surfaces_improving_team_without_changing_probabilities(monkeypatch):
    monkeypatch.setattr(predictor, "MIN_COMPETITION_RESULTS", 1)
    history = []
    for index in range(10):
        a_wins = index >= 5
        history.append({
            "event_id": f"form-{index}", "sport": "football", "competition_id": "eng_premier_league",
            "start_time": f"2026-11-{index + 1:02d}T12:00:00Z",
            "participant_a": "A", "participant_b": ("B" if index == 9 else f"Opponent {index}"),
            "score_a": 2 if a_wins else 0, "score_b": 0 if a_wins else 2,
        })
    event = {
        "event_id": "form-upcoming", "sport": "football", "competition_id": "eng_premier_league",
        "start_time": "2026-12-01T12:00:00Z", "participant_a": "A", "participant_b": "B",
    }
    result = predictor.predict_event(event, history, min_team_matches=1)
    intelligence = result["recent_form_intelligence"]
    assert intelligence["status"] == "evidence_available"
    assert any(signal["type"] == "form_improvement" and signal["side"] == "a" for signal in intelligence["signals"])
    assert intelligence["use"] == "diagnostic_only_not_a_probability_or_betting_gate"

    probabilities_with_signals = result["probabilities"]
    monkeypatch.setattr(
        predictor, "_recent_form_intelligence",
        lambda *args, **kwargs: {"status": "insufficient_recent_history", "signals": []},
    )
    without_diagnostics = predictor.predict_event(event, history, min_team_matches=1)
    assert without_diagnostics["probabilities"] == probabilities_with_signals


def test_recent_form_does_not_emit_advantage_from_too_few_matches(monkeypatch):
    monkeypatch.setattr(predictor, "MIN_COMPETITION_RESULTS", 1)
    history = []
    for index in range(2):
        history.append({
            "event_id": f"short-{index}", "sport": "football", "competition_id": "eng_premier_league",
            "start_time": f"2026-11-{index + 1:02d}T12:00:00Z",
            "participant_a": "A", "participant_b": "B",
            "score_a": 3, "score_b": 0,
        })
    event = {
        "event_id": "short-upcoming", "sport": "football", "competition_id": "eng_premier_league",
        "start_time": "2026-12-01T12:00:00Z", "participant_a": "A", "participant_b": "B",
    }
    result = predictor.predict_event(event, history, min_team_matches=1)
    assert result["recent_form_intelligence"]["signals"] == []


def test_recently_improving_lower_rated_team_is_flagged_as_hidden_underdog():
    history = []
    for index in range(6):
        # A was improving earlier, then declined; B has turned its form around.
        if index < 3:
            history.append((f"2026-11-{index + 1:02d}", "A", f"A-opponent-{index}", 3, 0))
            history.append((f"2026-11-{index + 1:02d}", "B", f"B-opponent-{index}", 0, 2))
        else:
            history.append((f"2026-11-{index + 1:02d}", "A", f"A-opponent-{index}", 0, 2))
            history.append((f"2026-11-{index + 1:02d}", "B", f"B-opponent-{index}", 2, 0))
    history.sort(key=lambda row: row[0])

    intelligence = predictor._recent_form_intelligence(
        history, "football", "A", "B", rating_a=1600, rating_b=1400,
    )
    assert any(
        signal["type"] == "underdog_recent_form_signal" and signal["side"] == "b"
        for signal in intelligence["signals"]
    )
