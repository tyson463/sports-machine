"""Sports and competition registry for Sports Machine.

This registry describes intended coverage and capability gates. Listing a
competition or market never means its data feed is connected or its model is
validated. Those states must be earned independently through evidence.
"""
from copy import deepcopy

STATUSES = ("planned", "configured", "historical_tested", "validated", "live")

SPORTS = {
    "football": {
        "name": "Association football",
        "engine": "football_pipeline",
        "markets": [
            "1x2", "double_chance", "draw_no_bet", "totals",
            "both_teams_to_score", "asian_handicap", "team_totals",
            "corners", "cards",
        ],
    },
    "basketball": {
        "name": "Basketball",
        "engine": "basketball_engine",
        "markets": ["moneyline", "spread", "game_totals", "quarter_totals", "team_totals"],
    },
    "tennis": {
        "name": "Tennis",
        "engine": "tennis_engine",
        "markets": ["match_winner", "set_winner", "total_games", "game_handicap"],
    },
    "baseball": {
        "name": "Baseball",
        "engine": "baseball_engine",
        "markets": ["moneyline", "run_line", "game_totals", "team_totals"],
    },
    "ice_hockey": {
        "name": "Ice hockey",
        "engine": "ice_hockey_engine",
        "markets": ["moneyline", "puck_line", "game_totals", "period_totals"],
    },
    "american_football": {
        "name": "American football",
        "engine": "american_football_engine",
        "markets": ["moneyline", "point_spread", "game_totals", "team_totals"],
    },
    "cricket": {
        "name": "Cricket", "engine": "cricket_engine",
        "markets": ["match_winner", "match_totals"],
    },
    "rugby_league": {
        "name": "Rugby league", "engine": "rugby_league_engine",
        "markets": ["match_winner", "handicap", "match_totals"],
    },
    "rugby_union": {
        "name": "Rugby union", "engine": "rugby_union_engine",
        "markets": ["match_winner", "handicap", "match_totals"],
    },
    "handball": {
        "name": "Handball", "engine": "handball_engine",
        "markets": ["match_winner", "handicap", "match_totals"],
    },
    "aussie_rules": {
        "name": "Aussie rules", "engine": "aussie_rules_engine",
        "markets": ["match_winner", "handicap", "match_totals"],
    },
    "lacrosse": {
        "name": "Lacrosse", "engine": "lacrosse_engine",
        "markets": ["match_winner", "handicap", "match_totals"],
    },
    "mma": {
        "name": "Mixed martial arts", "engine": "mma_engine",
        "markets": ["fight_winner"],
    },
    "boxing": {
        "name": "Boxing", "engine": "boxing_engine",
        "markets": ["fight_winner"],
    },
}

# Competition identifiers are stable internal keys. Provider mappings are
# marked configured; unmapped entries remain planned. None is model-validated.
_COMPETITIONS = [
    ("football", "eng_premier_league", "Premier League", "England"),
    ("football", "eng_championship", "Championship", "England"),
    ("football", "esp_la_liga", "La Liga", "Spain"),
    ("football", "ita_serie_a", "Serie A", "Italy"),
    ("football", "ger_bundesliga", "Bundesliga", "Germany"),
    ("football", "fra_ligue_1", "Ligue 1", "France"),
    ("football", "ned_eredivisie", "Eredivisie", "Netherlands"),
    ("football", "por_primeira_liga", "Primeira Liga", "Portugal"),
    ("football", "sco_premiership", "Scottish Premiership", "Scotland"),
    ("football", "uefa_champions_league", "UEFA Champions League", "Europe"),
    ("football", "uefa_europa_league", "UEFA Europa League", "Europe"),
    ("football", "caf_champions_league", "CAF Champions League", "Africa"),
    ("football", "caf_africa_cup", "Africa Cup of Nations", "Africa"),
    ("football", "ken_premier_league", "Kenyan Premier League", "Kenya"),
    ("football", "bra_serie_a", "Brasileirao Serie A", "Brazil"),
    ("football", "arg_primera", "Argentine Primera Division", "Argentina"),
    ("football", "usa_mls", "Major League Soccer", "United States"),
    ("football", "fifa_world_cup", "FIFA World Cup", "International"),
    ("football", "mex_liga_mx", "Liga MX", "Mexico"),
    ("football", "esp_copa_del_rey", "Copa del Rey", "Spain"),
    ("football", "jpn_j1", "J1 League", "Japan"),
    ("football", "sau_pro_league", "Saudi Pro League", "Saudi Arabia"),
    ("football", "tur_super_lig", "Super Lig", "Türkiye"),
    ("basketball", "nba", "NBA", "United States"),
    ("basketball", "wnba", "WNBA", "United States"),
    ("basketball", "euroleague", "EuroLeague", "Europe"),
    ("basketball", "ncaa_mens", "NCAA Men's Basketball", "United States"),
    ("basketball", "ncaa_womens", "NCAA Women's Basketball", "United States"),
    ("tennis", "atp_tour", "ATP Tour", "International"),
    ("tennis", "wta_tour", "WTA Tour", "International"),
    ("tennis", "atp_challenger", "ATP Challenger Tour", "International"),
    ("tennis", "wta_125", "WTA 125", "International"),
    ("tennis", "grand_slams", "Grand Slam tournaments", "International"),
    ("baseball", "mlb", "Major League Baseball", "United States"),
    ("ice_hockey", "nhl", "National Hockey League", "North America"),
    ("american_football", "nfl", "National Football League", "United States"),
    ("american_football", "ncaaf", "NCAA Football", "United States"),
    ("american_football", "cfl", "Canadian Football League", "Canada"),
    ("cricket", "cricket_ipl", "Indian Premier League", "India"),
    ("cricket", "cricket_big_bash", "Big Bash League", "Australia"),
    ("cricket", "cricket_test_match", "Test Matches", "International"),
    ("cricket", "cricket_international_t20", "International T20", "International"),
    ("cricket", "cricket_odi", "One Day Internationals", "International"),
    ("cricket", "cricket_psl", "Pakistan Super League", "Pakistan"),
    ("rugby_league", "rugby_league_nrl", "National Rugby League", "Australia"),
    ("rugby_league", "rugby_league_nrlw", "NRL Women", "Australia"),
    ("rugby_union", "rugby_union_six_nations", "Six Nations", "Europe"),
    ("handball", "handball_germany_bundesliga", "Handball Bundesliga", "Germany"),
    ("aussie_rules", "aussierules_afl", "Australian Football League", "Australia"),
    ("aussie_rules", "aussierules_aflw", "AFL Women", "Australia"),
    ("lacrosse", "lacrosse_pll", "Premier Lacrosse League", "United States"),
    ("lacrosse", "lacrosse_ncaa", "NCAA Lacrosse", "United States"),
    ("mma", "mma_mixed_martial_arts", "Mixed Martial Arts", "International"),
    ("boxing", "boxing_boxing", "Boxing", "International"),
]

PROVIDER_MAPPED_MARKETS = {
    "eng_premier_league": ["1x2"],
    "eng_championship": ["1x2"],
    "esp_la_liga": ["1x2"],
    "ita_serie_a": ["1x2"],
    "ger_bundesliga": ["1x2"],
    "fra_ligue_1": ["1x2"],
    "ned_eredivisie": ["1x2"],
    "por_primeira_liga": ["1x2"],
    "sco_premiership": ["1x2"],
    "uefa_champions_league": ["1x2"],
    "uefa_europa_league": ["1x2"],
    "arg_primera": ["1x2"],
    "usa_mls": ["1x2"],
    "fifa_world_cup": ["1x2"],
    "mex_liga_mx": ["1x2"],
    "esp_copa_del_rey": ["1x2"],
    "jpn_j1": ["1x2"],
    "sau_pro_league": ["1x2"],
    "tur_super_lig": ["1x2"],
    "nba": ["moneyline"],
    "atp_tour": ["match_winner"],
    "wta_tour": ["match_winner"],
    "atp_challenger": ["match_winner"],
    "wta_125": ["match_winner"],
    "grand_slams": ["match_winner"],
    "euroleague": ["moneyline"],
    "ncaa_mens": ["moneyline"],
    "ncaa_womens": ["moneyline"],
    "nfl": ["moneyline"],
    "ncaaf": ["moneyline"],
    "cfl": ["moneyline"],
    "aussierules_afl": ["match_winner"],
    "boxing_boxing": ["fight_winner"],
    "cricket_big_bash": ["match_winner"],
    "cricket_international_t20": ["match_winner"],
    "cricket_odi": ["match_winner"],
    "cricket_test_match": ["match_winner"],
    "handball_germany_bundesliga": ["match_winner"],
    "nhl": ["moneyline"],
    "mma_mixed_martial_arts": ["fight_winner"],
    "rugby_league_nrl": ["match_winner"],
    "rugby_union_six_nations": ["match_winner"],
}

COMPETITIONS = {
    key: {
        "id": key,
        "sport": sport,
        "name": name,
        "region": region,
        "status": "configured" if key in PROVIDER_MAPPED_MARKETS else "planned",
        "data_status": "provider_mapped" if key in PROVIDER_MAPPED_MARKETS else "not_connected",
        "historical_depth": None,
        "validation": "not_tested",
        "markets_enabled": list(PROVIDER_MAPPED_MARKETS.get(key, [])),
        "notes": (
            "Provider mapping is configured; current feed freshness and model validation are checked separately."
            if key in PROVIDER_MAPPED_MARKETS
            else "Catalogue entry only; provider coverage and model performance not established."
        ),
    }
    for sport, key, name, region in _COMPETITIONS
}


def get_sport(sport_id):
    """Return a copy of a sport definition, or None for an unknown sport."""
    item = SPORTS.get(str(sport_id).strip().lower())
    return deepcopy(item) if item else None


def get_competition(competition_id):
    """Return a copy of a competition record, or None if unknown."""
    item = COMPETITIONS.get(str(competition_id).strip().lower())
    return deepcopy(item) if item else None


def list_competitions(sport=None, status=None):
    """List catalogue entries, optionally filtered by sport and status."""
    sport_filter = str(sport).strip().lower() if sport is not None else None
    status_filter = str(status).strip().lower() if status is not None else None
    if status_filter is not None and status_filter not in STATUSES:
        raise ValueError(f"status must be one of: {', '.join(STATUSES)}")
    rows = [
        deepcopy(item) for item in COMPETITIONS.values()
        if (sport_filter is None or item["sport"] == sport_filter)
        and (status_filter is None or item["status"] == status_filter)
    ]
    return sorted(rows, key=lambda row: (row["sport"], row["name"]))


def coverage_report():
    """Summarize registered sports and competition readiness without overstating it."""
    by_sport = {}
    for sport_id, definition in SPORTS.items():
        competitions = [c for c in COMPETITIONS.values() if c["sport"] == sport_id]
        by_sport[sport_id] = {
            "name": definition["name"],
            "engine": definition["engine"],
            "competitions_registered": len(competitions),
            "configured": sum(c["status"] == "configured" for c in competitions),
            "historical_tested": sum(c["status"] == "historical_tested" for c in competitions),
            "validated": sum(c["status"] == "validated" for c in competitions),
            "live": sum(c["status"] == "live" for c in competitions),
            "markets_catalogued": list(definition["markets"]),
        }
    return {
        "sports_registered": len(SPORTS),
        "competitions_registered": len(COMPETITIONS),
        "by_sport": by_sport,
        "warning": "Catalogue coverage is not data-feed coverage, model validation, or live-market availability.",
    }
