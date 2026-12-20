from datetime import datetime, timezone

import pytest

from match_intelligence import build_match_intelligence


def _dt(day):
    return datetime.fromisoformat(f"2026-12-{day:02d}T12:00:00+00:00")


def _history():
    rows = []
    # A: low earlier scoring, strong recent scoring, and a long rest gap.
    for day in range(1, 6):
        rows.append((_dt(day), "A", f"A-opponent-{day}", 1, 0))
    for day in range(6, 11):
        rows.append((_dt(day), "A", f"A-opponent-{day}", 3, 0))
    # B: recent defensive deterioration, with away fixtures.
    for day in range(1, 6):
        rows.append((_dt(day), f"B-opponent-{day}", "B", 0, 2))
    for day in range(6, 11):
        rows.append((_dt(day), f"B-opponent-{day}", "B", 3, 2))
    # Three prior meetings; A has the matchup advantage.
    rows.extend([
        (_dt(12), "A", "B", 5, 0),
        (_dt(13), "A", "B", 5, 0),
        (_dt(14), "A", "B", 5, 0),
        (_dt(15), "A", "A-late-opponent-1", 5, 0),
        (_dt(16), "A", "A-late-opponent-2", 5, 0),
        (_dt(17), "A", "A-late-opponent-3", 5, 0),
        (_dt(18), "A", "A-late-opponent-4", 5, 0),
        (_dt(19), "A", "A-late-opponent-5", 5, 0),
    ])
    return sorted(rows, key=lambda row: row[0])


def _event(context=None):
    event = {
        "event_id": "upcoming",
        "sport": "football",
        "competition_id": "test_league",
        "start_time": "2026-12-20T12:00:00Z",
        "participant_a": "A",
        "participant_b": "B",
    }
    if context is not None:
        event["match_intelligence_context"] = context
    return event


def test_history_signals_surface_form_context_without_probabilities():
    result = build_match_intelligence(_history(), _event())
    types = {signal["type"] for signal in result["signals"]}
    assert "scoring_momentum" in types
    assert "defensive_deterioration" in types
    assert "head_to_head_matchup" in types
    assert "rest_advantage" in types
    assert result["use"] == "diagnostic_only_not_a_probability_or_betting_gate"
    assert result["signal_status"]["comeback_ability"] == "not_available"


def test_external_context_requires_source_and_pre_kickoff_timestamp():
    context = {
        "comeback_ability": {
            "side": "a", "evidence": "Recovered from losing positions in prior matches",
            "source": "verified_event_timeline", "verified": True, "observed_at": "2026-12-19T10:00:00Z",
            "sample_matches": 8,
        },
        "tactical_mismatch": {
            "side": "b", "evidence": "Unattributed claim",
            "observed_at": "2026-12-19T10:00:00Z",
        },
        "market_movement": {
            "side": "a", "evidence": "Price shortened after lineup news",
            "source": "bookmaker_snapshot", "verified": True, "observed_at": "2026-12-21T10:00:00Z",
        },
    }
    result = build_match_intelligence(_history(), _event(context))
    signals = {signal["type"]: signal for signal in result["signals"]}
    assert signals["comeback_ability"]["source"] == "verified_event_timeline"
    assert signals["comeback_ability"]["source_verified"] is True
    assert "tactical_mismatch" not in signals
    assert "market_movement" not in signals
    assert result["signal_status"]["tactical_mismatch"] == "rejected_unverified_or_not_pre_kickoff"
    assert result["signal_status"]["market_movement"] == "rejected_unverified_or_not_pre_kickoff"


def test_insufficient_history_does_not_invent_historical_signals():
    result = build_match_intelligence([], _event())
    assert result["signals"] == []
    assert result["status"] == "no_verified_signal"


def test_independent_predictor_exposes_match_intelligence_without_replacing_probabilities(monkeypatch):
    import independent_sports_predictor as predictor

    monkeypatch.setattr(predictor, "MIN_COMPETITION_RESULTS", 1)
    rows = []
    for index, (start, home, away, score_home, score_away) in enumerate(_history()):
        rows.append({
            "event_id": f"history-{index}",
            "sport": "football",
            "competition_id": "test_league",
            "start_time": start.isoformat(),
            "participant_a": home,
            "participant_b": away,
            "score_a": score_home,
            "score_b": score_away,
        })
    event = _event()
    result = predictor.predict_event(event, rows, min_team_matches=1)
    assert result["status"] == "prediction_available"
    assert result["match_intelligence"]["use"] == "diagnostic_only_not_a_probability_or_betting_gate"
    assert sum(result["probabilities"].values()) == pytest.approx(1.0)


def test_future_and_out_of_order_history_cannot_change_intelligence():
    history = _history()
    baseline = build_match_intelligence(history, _event())
    future_contamination = history + [
        (_dt(20), "A", "B", 0, 20),
        (_dt(21), "B", "A", 0, 20),
    ]
    contaminated = build_match_intelligence(list(reversed(future_contamination)), _event())
    assert contaminated == baseline
