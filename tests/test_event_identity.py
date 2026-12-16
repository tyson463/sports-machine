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
        "2026-12-16T20:30:00+00:00",
    )
    assert first == second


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


def test_nba_bookmaker_abbreviations_join_the_same_fixture_identity():
    pairs = [
        ("Boston Celtics", "BOS Celtics"),
        ("Brooklyn Nets", "BKN Nets"),
        ("Charlotte Hornets", "CHA Hornets"),
        ("Chicago Bulls", "CHI Bulls"),
        ("Cleveland Cavaliers", "CLE Cavaliers"),
        ("Dallas Mavericks", "DAL Mavericks"),
        ("Detroit Pistons", "DET Pistons"),
        ("Houston Rockets", "HOU Rockets"),
        ("Indiana Pacers", "IND Pacers"),
        ("Memphis Grizzlies", "MEM Grizzlies"),
        ("Miami Heat", "MIA Heat"),
        ("Milwaukee Bucks", "MIL Bucks"),
        ("Minnesota Timberwolves", "MIN Timberwolves"),
        ("New Orleans Pelicans", "NO Pelicans"),
        ("Phoenix Suns", "PHX Suns"),
        ("Sacramento Kings", "SAC Kings"),
        ("Toronto Raptors", "TOR Raptors"),
        ("Washington Wizards", "WAS Wizards"),
        ("Golden State Warriors", "GS Warriors"),
        ("Oklahoma City Thunder", "OKC Thunder"),
        ("New York Knicks", "NY Knicks"),
        ("San Antonio Spurs", "SA Spurs"),
    ]
    for full_name, short_name in pairs:
        full = canonical_event_id(
            "basketball", "nba", full_name, "Opponent",
            "2026-12-17T00:00:00+00:00",
        )
        short = canonical_event_id(
            "basketball", "nba", short_name, "Opponent",
            "2026-12-17T00:10:00+00:00",
        )
        assert full == short, (full_name, short_name)


def test_nhl_bookmaker_abbreviations_join_the_same_fixture_identity():
    pairs = [
        ("Anaheim Ducks", "ANA Ducks"),
        ("Colorado Avalanche", "COL Avalanche"),
        ("New York Islanders", "NY Islanders"),
        ("New York Rangers", "NY Rangers"),
        ("Philadelphia Flyers", "PHI Flyers"),
        ("San Jose Sharks", "SJ Sharks"),
        ("Vancouver Canucks", "VAN Canucks"),
        ("Vegas Golden Knights", "VGS Golden Knights"),
        ("Washington Capitals", "WAS Capitals"),
    ]
    for full_name, short_name in pairs:
        full = canonical_event_id(
            "ice_hockey", "nhl", full_name, "Opponent",
            "2026-12-17T00:30:00+00:00",
        )
        short = canonical_event_id(
            "ice_hockey", "nhl", short_name, "Opponent",
            "2026-12-17T00:37:00+00:00",
        )
        assert full == short, (full_name, short_name)
