from event_identity import canonical_event_id


def test_tennis_identity_is_independent_of_player_order_and_small_schedule_differences():
    first = canonical_event_id(
        "tennis", "atp_challenger", "Player One", "Player Two",
        "2026-12-16T12:00:00+00:00",
    )
    reversed_order = canonical_event_id(
        "tennis", "atp_challenger", "Player Two", "Player One",
        "2026-12-16T14:00:00+00:00",
    )
    assert first == reversed_order


def test_team_sport_identity_preserves_home_away_order():
    first = canonical_event_id(
        "basketball", "nba", "Team A", "Team B", "2026-12-16T12:00:00+00:00"
    )
    reversed_order = canonical_event_id(
        "basketball", "nba", "Team B", "Team A", "2026-12-16T12:00:00+00:00"
    )
    assert first != reversed_order
