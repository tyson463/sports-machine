"""Conservative ESPN-to-slip settlement adapter.

Matches only exact participant names and near-exact kickoff times. It settles
winner markets only; unsupported market families and ambiguous matches remain
pending for a market-aware adapter or manual review.
"""
from datetime import datetime, timezone

from slip_result_ledger import initialize_slip_ledger, record_leg_result_observation
from espn_score_api import ESPN_LEAGUES, BASE_URL
from sport_market_registry import COMPETITIONS


WINNER_MARKETS = {"moneyline", "match_winner", "fight_winner", "1x2", "draw_no_bet"}

# Every ESPN scoreboard key is tied to one internal competition. A sport-wide
# match is never allowed to settle a leg from a different league.
ESPN_COMPETITIONS = {
    "soccer_uefa_europa_league": "uefa_europa_league",
    "soccer_uefa_champs_league": "uefa_champions_league",
    "soccer_epl": "eng_premier_league",
    "soccer_efl_champ": "eng_championship",
    "soccer_spain_la_liga": "esp_la_liga",
    "soccer_italy_serie_a": "ita_serie_a",
    "soccer_germany_bundesliga": "ger_bundesliga",
    "soccer_france_ligue_one": "fra_ligue_1",
    "soccer_netherlands_eredivisie": "ned_eredivisie",
    "soccer_portugal_primeira_liga": "por_primeira_liga",
    "soccer_spl": "sco_premiership",
    "soccer_argentina_primera_division": "arg_primera",
    "soccer_usa_mls": "usa_mls",
    "soccer_japan_j_league": "jpn_j1",
    "soccer_saudi_arabia_pro_league": "sau_pro_league",
    "soccer_turkey_super_league": "tur_super_lig",
    "icehockey_nhl": "nhl",
    "baseball_mlb": "mlb",
    "basketball_nba": "nba",
    "basketball_wnba": "wnba",
    "basketball_euroleague": "euroleague",
    "basketball_ncaab": "ncaa_mens",
    "basketball_wncaab": "ncaa_womens",
    "americanfootball_nfl": "nfl",
}


def _norm(value):
    return " ".join(str(value or "").strip().casefold().split())


def _parse_time(value):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamps must include timezone")
    return parsed.astimezone(timezone.utc)


def _score_winner_name(event):
    scores = event.get("scores")
    if not isinstance(scores, list) or len(scores) != 2:
        return None
    try:
        values = [int(item["score"]) for item in scores]
        names = [_norm(item["name"]) for item in scores]
    except (KeyError, TypeError, ValueError):
        return None
    if not all(names) or names[0] == names[1]:
        return None
    if values[0] == values[1]:
        return "draw"
    return names[0] if values[0] > values[1] else names[1]


def settle_from_espn_feed(connection, feed, *, observed_at=None):
    """Append evidence-backed outcomes for uniquely matched supported winner legs."""
    initialize_slip_ledger(connection)
    if not isinstance(feed, dict) or feed.get("provider") != "espn":
        raise ValueError("an ESPN feed is required")
    sport_key = feed.get("sport_key")
    if sport_key not in ESPN_LEAGUES or sport_key not in ESPN_COMPETITIONS:
        raise ValueError("unsupported ESPN sport/competition mapping")
    source_url = feed.get("source_url")
    allowed_source_urls = {f"{BASE_URL}/{sport}/{league}/scoreboard" for sport, league in ESPN_LEAGUES[sport_key]}
    if not isinstance(source_url, str) or source_url not in allowed_source_urls:
        raise ValueError("feed must include the mapped HTTPS ESPN scoreboard source URL")
    observed_at = observed_at or feed.get("fetched_at")
    _parse_time(observed_at)
    events = [
        event for event in feed.get("events", [])
        if isinstance(event, dict) and event.get("completed") is True
        and event.get("id") and event.get("commence_time")
    ]
    # Ledger sport labels use normalized internal categories (e.g. football,
    # basketball, hockey); ESPN keys are mapped explicitly below.
    prefix = str(sport_key).split("_")[0]
    internal_sport = {
        "soccer": "football", "basketball": "basketball",
        "icehockey": "ice_hockey", "americanfootball": "american_football",
    }.get(prefix, prefix)
    competition_id = ESPN_COMPETITIONS[sport_key]
    expected_competition = COMPETITIONS[competition_id]["name"]
    rows = connection.execute("""
        SELECT leg_id, sport, competition, kickoff, market, selection, original_leg_json
        FROM settled_slip_legs WHERE sport = ? AND competition = ?
    """, (internal_sport, expected_competition)).fetchall()

    counts = {"observations_recorded": 0, "already_recorded": 0,
              "unmatched": 0, "ambiguous": 0, "unsupported_market": 0,
              "unsupported_sport_event": 0}
    for leg in rows:
        import json
        payload = json.loads(leg["original_leg_json"])
        market = _norm(leg["market"])
        if market not in WINNER_MARKETS:
            counts["unsupported_market"] += 1
            continue
        participant_a = _norm(payload.get("participant_a") or payload.get("home_team"))
        participant_b = _norm(payload.get("participant_b") or payload.get("away_team"))
        if not participant_a or not participant_b:
            counts["unmatched"] += 1
            continue
        kickoff = _parse_time(leg["kickoff"])
        matches = []
        for event in events:
            sides = {_norm(event.get("home_team")), _norm(event.get("away_team"))}
            if sides != {participant_a, participant_b}:
                continue
            event_time = _parse_time(event["commence_time"])
            if abs((event_time - kickoff).total_seconds()) > 6 * 60 * 60:
                continue
            matches.append(event)
        if len(matches) == 0:
            counts["unmatched"] += 1
            continue
        if len(matches) != 1:
            counts["ambiguous"] += 1
            continue
        event = matches[0]
        status_detail = _norm(event.get("status_detail"))
        if sport_key.startswith("soccer_") and any(
            marker in status_detail for marker in ("aet", "after extra time", "extra time", "penalty shootout", "penalties")
        ):
            counts["unsupported_sport_event"] += 1
            continue
        winner_name = _score_winner_name(event)
        if winner_name is None:
            counts["unsupported_sport_event"] += 1
            continue
        selection = _norm(leg["selection"])
        if winner_name == "draw":
            if market == "1x2":
                outcome = "won" if selection in {"draw", "tie", "x"} else "lost"
            elif market == "draw_no_bet":
                outcome = "void"
            else:
                # Do not assume a bookmaker's tie/push rule for two-way markets.
                counts["unsupported_sport_event"] += 1
                continue
        else:
            if selection == participant_a:
                selected_team = participant_a
            elif selection == participant_b:
                selected_team = participant_b
            else:
                counts["unmatched"] += 1
                continue
            if market == "1x2" and selection in {"draw", "tie", "x"}:
                outcome = "lost"
            elif market == "draw_no_bet" and selection in {"draw", "tie", "x"}:
                counts["unmatched"] += 1
                continue
            else:
                outcome = "won" if selected_team == winner_name else "lost"
        result = record_leg_result_observation(
            connection,
            leg_id=leg["leg_id"],
            outcome=outcome,
            source="ESPN scoreboard",
            source_url=source_url,
            observed_at=observed_at,
            evidence_reference=f"espn:{sport_key}:{event['id']}",
            verified=True,
        )
        key = "observations_recorded" if result["inserted"] else "already_recorded"
        counts[key] += 1
    return {
        "provider": "espn",
        "sport_key": sport_key,
        "status": "completed",
        **counts,
        "note": "Only uniquely matched completed winner markets in the mapped competition are recorded. Exact participant names and kickoff within six hours are required. 1X2 draws settle as draw outcomes; draw-no-bet draws are void. Soccer events marked after extra time or penalties, other tied two-way markets, totals, spreads, props, ambiguous and unmatched events remain unsettled.",
    }
