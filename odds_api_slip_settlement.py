"""Conservative The Odds API score-to-slip settlement adapter.

Uses the account's explicitly configured competition mapping, exact event/team
identity and the platform's deterministic score-market settlement rules. It
never infers outcomes for missing scores or unsupported market semantics.
"""
import json
from datetime import datetime, timezone

from slip_result_ledger import initialize_slip_ledger, record_leg_result_observation
from sport_market_registry import COMPETITIONS
from the_odds_api import BASE_URL
from slip_results import (
    WINNER_MARKETS, SPREAD_MARKETS, TOTAL_MARKETS,
    parse_final_score, settle_leg, normalize_name,
)

SUPPORTED_SCORE_MARKETS = (
    WINNER_MARKETS | SPREAD_MARKETS | TOTAL_MARKETS
    | {"both_teams_to_score", "double_chance"}
)


def _parse_time(value):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamps must include timezone")
    return parsed.astimezone(timezone.utc)


def settle_from_odds_api_feed(connection, feed, *, mapping, observed_at=None):
    """Append verified score outcomes only for uniquely matched ledger legs."""
    initialize_slip_ledger(connection)
    if not isinstance(feed, dict) or feed.get("provider") != "the_odds_api":
        raise ValueError("a The Odds API score feed is required")
    if not isinstance(mapping, dict):
        raise ValueError("an explicit competition mapping is required")
    competition_id = str(mapping.get("competition_id") or "").strip().lower()
    sport_key = str(mapping.get("provider_sport_key") or "").strip()
    sport = str(mapping.get("sport") or "").strip().lower()
    competition = COMPETITIONS.get(competition_id)
    if not competition or competition["sport"] != sport or not sport_key:
        raise ValueError("competition mapping does not match the registered sport")
    if feed.get("sport_key") != sport_key:
        raise ValueError("score feed sport key does not match the explicit competition mapping")
    source_url = feed.get("source_url")
    expected_url = f"{BASE_URL}/sports/{sport_key}/scores/"
    if source_url != expected_url:
        raise ValueError("feed must include the exact credential-free The Odds API scores URL")
    observed_at = observed_at or feed.get("fetched_at")
    _parse_time(observed_at)

    rows = connection.execute("""
        SELECT leg_id, event_id, sport, competition, kickoff, market,
               selection, original_leg_json
        FROM settled_slip_legs
        WHERE sport = ? AND competition = ?
    """, (sport, competition["name"])).fetchall()
    events = [
        item for item in feed.get("events", [])
        if isinstance(item, dict) and item.get("completed") is True
        and item.get("id") and item.get("commence_time")
    ]
    counts = {
        "observations_recorded": 0, "already_recorded": 0, "unmatched": 0,
        "ambiguous": 0, "unsupported_market": 0, "unsupported_score": 0,
        "review_required": 0,
    }
    for row in rows:
        leg = json.loads(row["original_leg_json"])
        market = str(row["market"] or "").strip().lower()
        if market not in SUPPORTED_SCORE_MARKETS:
            counts["unsupported_market"] += 1
            continue
        participant_a = str(leg.get("participant_a") or leg.get("home_team") or "").strip()
        participant_b = str(leg.get("participant_b") or leg.get("away_team") or "").strip()
        a_key, b_key = normalize_name(participant_a), normalize_name(participant_b)
        if not a_key or not b_key or a_key == b_key:
            counts["unmatched"] += 1
            continue
        kickoff = _parse_time(row["kickoff"])
        event_id = str(row["event_id"])
        direct_id = event_id.split(":")[-1]
        matches = []
        for event in events:
            if str(event.get("id")) not in {event_id, direct_id}:
                continue
            start = _parse_time(event["commence_time"])
            if abs((start - kickoff).total_seconds()) > 6 * 60 * 60:
                continue
            scores = event.get("scores")
            if not isinstance(scores, list):
                continue
            score_map = {
                normalize_name(item.get("name")): item.get("score")
                for item in scores if isinstance(item, dict) and item.get("name")
            }
            if a_key in score_map and b_key in score_map:
                matches.append((event, score_map))
        if not matches:
            # Fallback remains exact on both participants and kickoff; never use
            # token-subset/fuzzy matching to create a settlement.
            for event in events:
                start = _parse_time(event["commence_time"])
                if abs((start - kickoff).total_seconds()) > 6 * 60 * 60:
                    continue
                if normalize_name(event.get("home_team")) != a_key:
                    continue
                if normalize_name(event.get("away_team")) != b_key:
                    continue
                scores = event.get("scores")
                if not isinstance(scores, list):
                    continue
                score_map = {
                    normalize_name(item.get("name")): item.get("score")
                    for item in scores if isinstance(item, dict) and item.get("name")
                }
                if a_key in score_map and b_key in score_map:
                    matches.append((event, score_map))
        if not matches:
            counts["unmatched"] += 1
            continue
        if len(matches) != 1:
            counts["ambiguous"] += 1
            continue
        event, score_map = matches[0]
        normalized_event = {
            "completed": True,
            "home_team": participant_a,
            "away_team": participant_b,
            "scores": [
                {"name": participant_a, "score": score_map[a_key]},
                {"name": participant_b, "score": score_map[b_key]},
            ],
        }
        score = parse_final_score(normalized_event)
        if score is None:
            counts["unsupported_score"] += 1
            continue
        if score[0] == score[1] and market in WINNER_MARKETS and market not in {"1x2", "draw_no_bet"}:
            counts["review_required"] += 1
            continue
        outcome = settle_leg(leg, score)
        status = outcome.get("status")
        if status not in {"WON", "LOST", "VOID"}:
            counts["review_required"] += 1
            continue
        result = record_leg_result_observation(
            connection,
            leg_id=row["leg_id"],
            outcome=status.lower(),
            source="The Odds API scores",
            source_url=source_url,
            observed_at=observed_at,
            evidence_reference=f"the_odds_api:{sport_key}:{event.get('id')}",
            verified=True,
        )
        counts["observations_recorded" if result["inserted"] else "already_recorded"] += 1

    return {
        "provider": "the_odds_api",
        "sport_key": sport_key,
        "competition_id": competition_id,
        "status": "completed",
        **counts,
        "note": (
            "Settles only mapped competition legs with exact event/team identity, "
            "kickoff within six hours and supported numeric score-market rules. "
            "Unsupported scores, ambiguous events and uncertain tie rules remain pending."
        ),
    }
