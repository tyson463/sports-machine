from event_identity import canonical_event_id


def test_tennis_identity_is_independent_of_player_order_and_small_schedule_differences():
    first = canonical_event_id(
        "tennis", "atp_challenger", "Player One", "Player Two",
        "2026-12-16T12:00:00+00:00",
    )
    reversed_order = canonical_event_id(
        "tennis", "atp_challenger", "Player Two", "Player One",
        "2026-12-16T21:00:00+00:00",
    )
    assert first == reversed_order


def test_team_identity_normalizes_club_prefixes_and_aliases():
    first = canonical_event_id(
        "football", "ger_bundesliga", "FC Bayern München", "SV Werder Bremen",
        "2026-12-16T19:30:00+00:00",
    )
    second = canonical_event_id(
        "football", "ger_bundesliga", "Bayern Munich", "Werder Bremen",
        "2026-12-16T19:37:00+00:00",
    )
    assert first == second


def test_team_fixture_identity_does_not_split_nearby_kickoffs_at_half_hour_boundary():
    first = canonical_event_id(
        "ice_hockey", "nhl", "Philadelphia Flyers", "New York Rangers",
        "2026-12-17T00:30:00+00:00",
    )
    second = canonical_event_id(
        "ice_hockey", "nhl", "PHI Flyers", "NY Rangers",
        "2026-12-17T00:37:00+00:00",
    )
    assert first == second


def test_team_fixture_identity_keeps_distinct_same_team_matches_separate():
    first = canonical_event_id(
        "basketball", "nba", "Team A", "Team B", "2026-12-16T19:30:00+00:00"
    )
    second = canonical_event_id(
        "basketball", "nba", "Team A", "Team B", "2026-12-16T21:30:00+00:00"
    )
    assert first != second


def test_team_sport_identity_preserves_home_away_order():
    first = canonical_event_id(
        "basketball", "nba", "Team A", "Team B", "2026-12-16T12:00:00+00:00"
    )
    reversed_order = canonical_event_id(
        "basketball", "nba", "Team B", "Team A", "2026-12-16T12:00:00+00:00"
    )
    assert first != reversed_order



def test_italian_bookmaker_display_names_share_canonical_fixture_ids():
    pairs = [
        ("Frosinone", "Frosinone Calcio"),
        ("Lazio", "Lazio Rome"),
        ("Lecce", "US Lecce"),
        ("Inter", "Inter Milano"),
        ("Roma", "AS Roma"),
    ]
    for canonical, bookmaker in pairs:
        first = canonical_event_id(
            "football", "ita_serie_a", canonical, "Opponent",
            "2026-12-18T19:45:00+00:00",
        )
        second = canonical_event_id(
            "football", "ita_serie_a", bookmaker, "Opponent",
            "2026-12-18T19:45:00+00:00",
        )
        assert first == second, (canonical, bookmaker)



def test_nba_bookmaker_abbreviations_share_canonical_fixture_ids():
    pairs = [
        ("Boston Celtics", "BOS Celtics"),
        ("Washington Wizards", "WAS Wizards"),
        ("Orlando Magic", "ORL Magic"),
        ("Cleveland Cavaliers", "CLE Cavaliers"),
        ("Miami Heat", "MIA Heat"),
    ]
    for canonical, bookmaker in pairs:
        first = canonical_event_id(
            "basketball", "nba", canonical, "Opponent",
            "2026-12-17T00:00:00+00:00",
        )
        second = canonical_event_id(
            "basketball", "nba", bookmaker, "Opponent",
            "2026-12-17T00:07:00+00:00",
        )
        assert first == second, (canonical, bookmaker)


def test_nhl_bookmaker_abbreviations_share_canonical_fixture_ids():
    pairs = [
        ("Philadelphia Flyers", "PHI Flyers"),
        ("New York Rangers", "NY Rangers"),
        ("Anaheim Ducks", "ANA Ducks"),
        ("Vancouver Canucks", "VAN Canucks"),
        ("Vegas Golden Knights", "VGS Golden Knights"),
        ("Colorado Avalanche", "COL Avalanche"),
    ]
    for canonical, bookmaker in pairs:
        first = canonical_event_id(
            "ice_hockey", "nhl", canonical, "Opponent",
            "2026-12-17T00:30:00+00:00",
        )
        second = canonical_event_id(
            "ice_hockey", "nhl", bookmaker, "Opponent",
            "2026-12-17T00:30:00+00:00",
        )
        assert first == second, (canonical, bookmaker)


def test_kenya_bookmaker_football_aliases_share_canonical_fixture_ids():
    pairs = [
        ("Sassuolo", "Sassuolo Calcio"),
        ("Parma", "Parma Calcio"),
        ("Mainz", "FSV Mainz"),
        ("Cologne", "1. FC Cologne"),
        ("Bournemouth", "AFC Bournemouth"),
        ("Valencia", "Valencia CF"),
        ("Espanyol", "Espanyol Barcelona"),
        ("Liverpool", "Liverpool FC"),
        ("Tottenham", "Tottenham Hotspur"),
        ("Osasuna", "CA Osasuna"),
        ("Villarreal", "Villarreal CF"),
        ("Barcelona", "FC Barcelona"),
        ("Real Sociedad", "Real Sociedad San Sebastian"),
        ("Fiorentina", "ACF Fiorentina"),
        ("Bologna", "Bologna FC"),
        ("Brighton", "Brighton & Hove Albion"),
        ("Venezia", "Venezia FC"),
        ("Monza", "AC Monza"),
        ("Freiburg", "SC Freiburg"),
        ("Stuttgart", "VfB Stuttgart"),
        ("Celta", "RC Celta de Vigo"),
    ]
    for canonical, bookmaker in pairs:
        first = canonical_event_id(
            "football", "alias_test", canonical, "Opponent",
            "2026-12-19T14:00:00+00:00",
        )
        second = canonical_event_id(
            "football", "alias_test", bookmaker, "Opponent",
            "2026-12-19T14:07:00+00:00",
        )
        assert first == second, (canonical, bookmaker)


def test_cross_provider_german_and_nhl_team_names_share_fixture_ids():
    pairs = [
        ("Augsburg", "FC Augsburg"),
        ("Paderborn", "SC Paderborn 07"),
        ("Elversberg", "SV 07 Elversberg"),
        ("Hamburg", "Hamburg SV"),
        ("Hoffenheim", "TSG Hoffenheim"),
        ("Bayer Leverkusen", "Bayer 04 Leverkusen"),
        ("Cologne", "1. FC Köln"),
        ("Union Berlin", "1. FC Union Berlin"),
        ("Mainz", "1. FSV Mainz 05"),
        ("Monchengladbach", "Borussia M´gladbach"),
        ("Columbus Blue Jackets", "CLB Blue Jackets"),
        ("Utah Mammoth", "UTA Mammoth"),
    ]
    for canonical, provider_name in pairs:
        first = canonical_event_id(
            "football" if "Blue Jackets" not in canonical and "Mammoth" not in canonical else "ice_hockey",
            "alias_test", canonical, "Opponent", "2026-12-19T14:30:00+00:00",
        )
        second = canonical_event_id(
            "football" if "Blue Jackets" not in canonical and "Mammoth" not in canonical else "ice_hockey",
            "alias_test", provider_name, "Opponent", "2026-12-19T14:37:00+00:00",
        )
        assert first == second, (canonical, provider_name)
