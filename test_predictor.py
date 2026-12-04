from predictor import predict_match


def make_report(home_wins, away_wins, home_squad, away_squad):
    return {
        "fixture": {"home_team": "Arsenal", "away_team": "Chelsea"},
        "home_form": {"matches": 5, "wins": home_wins, "draws": 0},
        "away_form": {"matches": 5, "wins": away_wins, "draws": 0},
        "home_venue": {"home": {"matches": 3, "wins": home_wins, "draws": 0}},
        "away_venue": {"away": {"matches": 3, "wins": away_wins, "draws": 0}},
        "home_opponents": {"average_opponent_rating": 80},
        "away_opponents": {"average_opponent_rating": 80},
        "home_congestion": {"short_rest": False},
        "away_congestion": {"short_rest": False},
        "squad_comparison": {
            "home": {"availability_score": home_squad},
            "away": {"availability_score": away_squad},
        },
    }


def test_stronger_home_team_is_favoured():
    result = predict_match(make_report(5, 1, 95, 60))

    assert result["pick"] == "home"
    assert result["probabilities"]["home"] > result["probabilities"]["away"]


def test_stronger_away_team_is_favoured():
    result = predict_match(make_report(1, 5, 60, 95))

    assert result["pick"] == "away"


def test_probabilities_add_up_to_one():
    result = predict_match(make_report(3, 3, 80, 80))

    total = sum(result["probabilities"].values())

    assert abs(total - 1) < 0.01


def test_missing_data_gives_low_confidence_and_does_not_crash():
    result = predict_match({})

    assert result["confidence"] == "low"
    assert len(result["missing_data"]) == 6


def test_higher_team_rating_raises_home_chance():
    report = make_report(3, 3, 80, 80)
    even = predict_match(report)

    report["ratings"] = {"home_rating": 1700, "away_rating": 1500}
    stronger = predict_match(report)

    assert stronger["probabilities"]["home"] > even["probabilities"]["home"]
    
