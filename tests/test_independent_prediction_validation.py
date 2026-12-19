from independent_prediction_validation import evaluate_walk_forward


def _rows(sport="basketball", competition="nba", count=28):
    rows = []
    for index in range(count):
        rows.append({
            "event_id": f"game-{index}", "sport": sport,
            "competition_id": competition,
            "start_time": f"2026-11-{index + 1:02d}T12:00:00Z",
            "participant_a": "A", "participant_b": "B",
            "score_a": 110 if index % 2 else 95,
            "score_b": 95 if index % 2 else 110,
        })
    return rows


def test_walk_forward_uses_only_prior_events_and_no_odds():
    report = evaluate_walk_forward(_rows(), min_team_matches=1, min_competition_results=20)
    assert report["status"] == "completed"
    assert report["method"] == "strict_chronological_walk_forward"
    assert report["odds_used"] is False
    assert report["by_sport"]["basketball"]["model"]["samples"] > 0
    assert report["by_sport"]["basketball"]["outcome_classes"] == ["participant_a", "participant_b"]


def test_walk_forward_excludes_ties_for_no_draw_sports():
    rows = _rows()
    rows[-1] = dict(rows[-1], score_a=100, score_b=100)
    report = evaluate_walk_forward(rows, min_team_matches=1, min_competition_results=20)
    assert report["skipped"]["tie_in_no_draw_sport"] == 1


def test_walk_forward_scores_football_as_three_way():
    rows = _rows("football", "eng_premier_league")
    rows[2] = dict(rows[2], score_a=1, score_b=1)
    report = evaluate_walk_forward(rows, min_team_matches=1, min_competition_results=20)
    assert report["by_sport"]["football"]["outcome_classes"] == [
        "participant_a", "draw", "participant_b"
    ]
