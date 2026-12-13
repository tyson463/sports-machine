"""Conservative ESPN-to-slip settlement adapter.

Matches only exact participant names and near-exact kickoff times. It settles
winner markets only; unsupported market families and ambiguous matches remain
pending for a market-aware adapter or manual review.
"""
from datetime import datetime, timezone

from slip_result_ledger import record_leg_result_observation
from espn_score_api import ESPN_LEAGUES


WINNER_MARKETS = {"moneyline", "match_winner", "fight_winner"}


def _norm(value):
    return " ".join(str(value or "").strip().casefold().split())


def _parse_time(value):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamps must include timezone")
    return parsed.astimezone(timezone.utc)


def _score_winner(event):
    scores = event.get("scores")
    if not isinstance(scores, list) or len(scores) != 2:
        return None
    try:
        values = [int(item["score"]) for item in scores]
    except (KeyError, TypeError, ValueError):
        return None
    if values[0] == values[1]:
        return "draw"
    return "a" if values[0] > values[1] else "b"


def settle_from_espn_feed(connection, feed, *, observed_at=None):
    """Append evidence-backed outcomes for uniquely matched supported winner legs."""
    if not isinstance(feed, dict) or feed.get("provider") != "espn":
        raise ValueError("an ESPN feed is required")
    sport_key = feed.get("sport_key")
    if sport_key not in ESPN_LEAGUES:
        raise ValueError("unsupported ESPN sport mapping")
    source_url = feed.get("source_url")
    if not isinstance(source_url, str) or not source_url.startswith("https://"):
        raise ValueError("feed must include its HTTPS scoreboard source URL")
    observed_at = observed_at or feed.get("fetched_at")
    _parse_time(observed_at)
    events = [
        event for event in feed.get("events", [])
        if isinstance(event, dict) and event.get("completed") is True
        and event.get("id") and event.get("commence_time")
    ]
    rows = connection.execute("""
        SELECT leg_id, sport, competition, kickoff, market, selection, original_leg_json
        FROM settled_slip_legs
        WHERE sport = ?
    """, (str(feed.get("sport_key") or "").split("_")[0],)).fetchall()
    # Ledger sport labels use normalized internal categories (e.g. football,
    # basketball, hockey); ESPN keys are mapped explicitly below.
    prefix = str(sport_key).split("_")[0]
    internal_sport = {
        "soccer": "football", "basketball": "basketball",
        "icehockey": "hockey", "americanfootball": "american_football",
    }.get(prefix, prefix)
    rows = connection.execute("""
        SELECT leg_id, sport, competition, kickoff, market, selection, original_leg_json
        FROM settled_slip_legs WHERE sport = ?
    """, (internal_sport,)).fetchall()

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
        winner = _score_winner(event)
        if winner is None:
            counts["unsupported_sport_event"] += 1
            continue
        selection = _norm(leg["selection"])
        if selection == participant_a:
            selected_side = "a"
        elif selection == participant_b:
            selected_side = "b"
        else:
            counts["unmatched"] += 1
            continue
        if winner == "draw":
            # A tied score does not settle moneyline/fight/match-winner safely;
            # bookmaker-specific tie/refund rules require a dedicated policy.
            counts["unsupported_sport_event"] += 1
            continue
        outcome = "won" if selected_side == winner else "lost"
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
        "note": "Only uniquely matched completed winner markets are recorded. Exact participant names and kickoff within six hours are required; totals, spreads, props, draws, ambiguous and unmatched events remain unsettled.",
    }
