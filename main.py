
from fastapi import FastAPI, Header, HTTPException, Request
from datetime import datetime, timedelta, timezone
from football_dashboard import football_dashboard
import hmac
import json
import os

from opportunity_service import add_opportunity, get_opportunities
from database import initialize_database
from football_service import analyze_match
from football_data import create_fixture
from fixture_service import save_fixture, get_fixtures
from football_intelligence_service import analyze_football_fixture
from sport_market_registry import get_sport, get_competition, list_competitions, coverage_report
from sports_data_contracts import validate_competition_mapping, validate_event_payload, validate_market_quote
from market_selection_service import build_market_candidates
from market_dependency import analyze_market_dependencies
from multi_market_optimizer import generate_slip_proposals
from the_odds_api import TheOddsApi, ProviderConfigurationError, ProviderRequestError, BASE_URL as ODDS_API_BASE_URL
from market_movement import summarize_market_movement
from sports_intelligence_service import summarize_event_market_intelligence
from independent_sports_predictor import predict_upcoming_events
from independent_prediction_validation import (
    evaluate_walk_forward, evaluate_football_totals_walk_forward_many,
)
from slip_builder import build_slips as build_football_slips
from automatic_slip_service import build_automatic_football_slips
from multi_sport_slip_service import build_multi_sport_slips
from market_model_registry import get_validated_market_model
from premium_dashboard import premium_account_page
from booking_provider_readiness import provider_readiness_report
import premium_access as premium
import premium_telegram as premium_telegram
from sports_market_store import (
    connect as connect_sports_market_db,
    list_event_observations,
    list_market_quotes,
    storage_report,
    provider_coverage_report,
    record_event,
    record_market_quote,
    record_slip_snapshot,
    list_slip_snapshots,
    get_slip_snapshot,
    apply_daily_slip_cap,
    record_event_result,
    list_event_results,
    list_event_results_for_competitions,
    result_coverage_report,
    list_recent_event_observations,
)
from espn_score_api import fetch_espn_scores, ESPN_LEAGUES
from espn_slip_settlement import settle_from_espn_feed
from odds_api_slip_settlement import settle_from_odds_api_feed
from slip_result_ledger import (
    record_proposed_slip,
    record_leg_result_observation,
    get_slip_settlement,
    slip_ledger_report,
)


app = FastAPI(
    title="Sports Machine",
    description="Football intelligence and match analysis platform",
    version="0.2.0"
)

initialize_database()


@app.get("/")
def home():
    return {
        "status": "active",
        "message": "Sports Machine is running!"
    }


@app.get("/health")
def health():
    return {"healthy": True}


@app.get("/booking-providers/readiness")
def booking_providers_readiness(sport: str = ""):
    """Return static provider readiness; never calls providers or authorizes a write."""
    requested_sports = [item.strip() for item in sport.split(",") if item.strip()]
    return provider_readiness_report(sports=requested_sports)


@app.post("/booking-codes/convert")
def convert_external_booking_code(
    payload: dict,
    authorization: str = Header(default=""),
):
    """Convert an existing code from a supported bookmaker without placing a bet."""
    expected_token = os.getenv("SPORTS_MACHINE_INGEST_TOKEN", "")
    if not expected_token:
        raise HTTPException(status_code=503, detail="Booking-code conversion is not configured.")
    scheme, _, supplied_token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not supplied_token or not hmac.compare_digest(supplied_token, expected_token):
        raise HTTPException(status_code=401, detail="Invalid ingestion credentials.")
    source_code = str(payload.get("source_code") or "").strip()
    source_bookmaker = str(payload.get("source_bookmaker") or "").strip()
    target_bookmaker = str(payload.get("target_bookmaker") or "").strip()
    if not source_code or not source_bookmaker or not target_bookmaker:
        raise HTTPException(status_code=422, detail="source_code, source_bookmaker and target_bookmaker are required.")
    try:
        from argbet_conversion import convert_source_code
        result = convert_source_code(
            source_code=source_code,
            source_platform=source_bookmaker,
            target=target_bookmaker,
            expected_legs=payload.get("expected_legs"),
        )
        return {"status": "converted", **result, "automated_bet_placement": False}
    except Exception as error:
        message = str(error)
        status_code = 503 if "ARGBET_API_KEY is not configured" in message else 422
        raise HTTPException(status_code=status_code, detail=message)




@app.get("/configuration")
def configuration_message():
    """Publish the current non-blocking multi-sport refresh and slip-generation policy."""
    return {
        "service": "Sports Machine",
        "configuration_status": "configured_pending_live_run_verification",
        "message": (
            "Sports Machine ingests market data through the configured quota-protected provider workflows "
            "and generates unapproved 2–3 leg slip proposals from fresh, eligible stored quotes. "
            "PinnFeed has been retired and is not an active provider."
        ),
        "schedule": {
            "provider_refresh": {
                "frequency": "provider-specific scheduled or explicitly requested refreshes",
                "quota_protected": True,
                "failure_blocks_slip_generation": False,
            },
            "slip_generation": {
                "frequency": "every_15_minutes",
                "maximum_quote_age_minutes": 15,
                "timezone": "UTC",
            },
        },
        "slip_generation": {
            "horizon_hours": 72,
            "max_quote_age_minutes": 15,
            "minimum_bookmakers": 3,
            "markets": "sport-specific supported mapped markets",
            "combined_odds_range": [2.50, 3.49],
            "legs_per_slip": [2, 3],
            "requires_eligible_stored_quotes": True,
        },
        "provider_scope": {
            "configured_providers": ["TheRundown", "MoviOdds", "OddsPapi (when credential is configured)", "BetPawa Kenya", "SportyBet Kenya", "free tennis API (when credential is configured)"],
            "competition_mapping_required": True,
            "retired_providers": ["PinnFeed"],
            "api_sports": "not_enabled_without_dedicated_egress_and_credentials",
        },
        "safety": {
            "automated_bet_placement": False,
            "approval_required": True,
            "market_consensus_is_not_a_validated_prediction": True,
        },
        "verification_note": (
            "This endpoint reports configuration, not successful execution. "
            "Check the latest continuous slip-builder artifact and provider refresh report "
            "to confirm each scheduled run completed."
        ),
    }


@app.get("/football/health")
def football_health():
    return {
        "status": "active",
        "module": "football intelligence"
    }


@app.post("/opportunities")
def create_opportunity(
    title: str,
    description: str = "",
    category: str = "",
    source: str = "",
    url: str = ""
):
    opportunity = {
        "title": title,
        "description": description,
        "category": category,
        "source": source,
        "url": url
    }

    score_result = add_opportunity(opportunity)

    return {
        "status": "created",
        "score": score_result["score"],
        "rating": score_result["rating"]
    }


@app.get("/opportunities")
def list_opportunities():
    return get_opportunities()


@app.get("/opportunities/scored")
def list_scored_opportunities():
    opportunities = get_opportunities()

    results = []

    for opportunity in opportunities:
        item = dict(opportunity)
        numeric_score = item["score"]

        if numeric_score >= 70:
            rating = "High"
        elif numeric_score >= 40:
            rating = "Medium"
        else:
            rating = "Low"

        item["score"] = numeric_score
        item["rating"] = rating

        results.append(item)

    return results


@app.post("/football/analyze")
def football_analyze(match: dict):
    try:
        return analyze_match(match)
    except (KeyError, ValueError) as error:
        raise HTTPException(status_code=422, detail=str(error))


@app.post("/football/intelligence/analyze")
def football_intelligence_analyze(request: dict):
    try:
        return analyze_football_fixture(
            home_team=request.get("home_team"),
            away_team=request.get("away_team"),
            kickoff=request.get("kickoff"),
            matches=request.get("matches"),
            home_players=request.get("home_players"),
            away_players=request.get("away_players")
        )
    except (KeyError, ValueError, TypeError) as error:
        raise HTTPException(status_code=422, detail=str(error))


@app.post("/football/fixtures/validate")
def validate_football_fixture(fixture: dict):
    try:
        validated_fixture = create_fixture(
            fixture.get("home_team"),
            fixture.get("away_team"),
            fixture.get("kickoff"),
            fixture.get("competition")
        )

        storage_result = save_fixture(validated_fixture)

        return {
            "status": "valid",
            "storage": storage_result,
            "fixture": validated_fixture
        }

    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))


@app.get("/football/fixtures")
def list_football_fixtures():
    return get_fixtures()
    


@app.get("/sports")
def list_sports():
    from sport_market_registry import SPORTS
    return [
        {"id": sport_id, **definition}
        for sport_id, definition in SPORTS.items()
    ]


@app.get("/sports/providers/the-odds-api/sports")
def discover_odds_api_sports(all_sports: bool = False):
    """Return account-visible provider sport keys; no internal mapping is implied."""
    try:
        return {
            "provider": "the_odds_api",
            "mapping_required": True,
            "sports": TheOddsApi().list_sports(all_sports=all_sports),
        }
    except ProviderConfigurationError as error:
        raise HTTPException(status_code=503, detail=str(error))
    except ProviderRequestError as error:
        raise HTTPException(status_code=502, detail=str(error))


@app.post("/sports/providers/pinnfeed/sync")
def sync_pinnfeed_provider(
    authorization: str = Header(default=""),
    pinnfeed_key: str = Header(default="", alias="X-PinnFeed-Key"),
):
    """Retired endpoint: PinnFeed is no longer an approved Sports Machine provider."""
    raise HTTPException(
        status_code=410,
        detail="PinnFeed integration has been retired. Use an active configured provider instead.",
    )


@app.post("/sports/providers/sportybet/sync")
def sync_sportybet_provider(authorization: str = Header(default="")):
    """Refresh free public SportyBet Kenya football 1X2 markets into shared storage."""
    expected_token = os.getenv("SPORTS_MACHINE_INGEST_TOKEN", "")
    scheme, _, supplied_token = authorization.partition(" ")
    if not expected_token:
        raise HTTPException(status_code=503, detail="Provider ingestion is not configured.")
    if scheme.lower() != "bearer" or not supplied_token or not hmac.compare_digest(supplied_token, expected_token):
        raise HTTPException(status_code=401, detail="Invalid ingestion credentials.")
    from sportybet_sync import sync
    result = sync()
    if result.get("status") == "provider_error":
        raise HTTPException(status_code=502, detail={"provider": "sportybet", "message": result.get("error", "Provider request failed.")})
    return result


@app.post("/sports/data/ingest/events")
def ingest_sports_events(
    payload: dict,
    authorization: str = Header(default=""),
):
    """Authenticated, bounded, idempotent batch ingestion for trusted sync jobs."""
    expected_token = os.getenv("SPORTS_MACHINE_INGEST_TOKEN", "")
    if not expected_token:
        raise HTTPException(
            status_code=503,
            detail="Provider ingestion is not configured on this deployment.",
        )
    scheme, _, supplied_token = authorization.partition(" ")
    if (
        scheme.lower() != "bearer"
        or not supplied_token
        or not hmac.compare_digest(supplied_token, expected_token)
    ):
        raise HTTPException(status_code=401, detail="Invalid ingestion credentials.")

    events = payload.get("events") if isinstance(payload, dict) else None
    if not isinstance(events, list) or not events:
        raise HTTPException(status_code=422, detail="'events' must be a non-empty list.")
    if len(events) > 250:
        raise HTTPException(status_code=413, detail="A batch may contain at most 250 events.")

    connection = connect_sports_market_db()
    inserted = 0
    replayed = 0
    try:
        for event in events:
            result = record_event(connection, event, commit=False)
            if result["inserted"]:
                inserted += 1
            else:
                replayed += 1
        connection.commit()
    except (KeyError, TypeError, ValueError) as error:
        connection.rollback()
        raise HTTPException(status_code=422, detail=str(error))
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

    return {
        "status": "ingested",
        "received": len(events),
        "inserted": inserted,
        "replayed": replayed,
    }


@app.post("/sports/data/ingest/quotes")
def ingest_sports_market_quotes(
    payload: dict,
    authorization: str = Header(default=""),
):
    """Authenticated, bounded, idempotent batch ingestion for market quotes."""
    expected_token = os.getenv("SPORTS_MACHINE_INGEST_TOKEN", "")
    if not expected_token:
        raise HTTPException(
            status_code=503,
            detail="Provider ingestion is not configured on this deployment.",
        )
    scheme, _, supplied_token = authorization.partition(" ")
    if (
        scheme.lower() != "bearer"
        or not supplied_token
        or not hmac.compare_digest(supplied_token, expected_token)
    ):
        raise HTTPException(status_code=401, detail="Invalid ingestion credentials.")

    quotes = payload.get("quotes") if isinstance(payload, dict) else None
    if not isinstance(quotes, list) or not quotes:
        raise HTTPException(status_code=422, detail="'quotes' must be a non-empty list.")
    if len(quotes) > 250:
        raise HTTPException(status_code=413, detail="A batch may contain at most 250 quotes.")

    connection = connect_sports_market_db()
    inserted = 0
    replayed = 0
    try:
        for quote in quotes:
            normalized = validate_market_quote(quote)
            matching_event = connection.execute(
                """SELECT 1 FROM sport_event_observations
                WHERE event_id = ? AND competition_id = ? AND sport = ? AND provider = ?
                LIMIT 1""",
                (
                    normalized["event_id"], normalized["competition_id"],
                    normalized["sport"], normalized["provider"],
                ),
            ).fetchone()
            if matching_event is None:
                raise ValueError(
                    "quote must reference an ingested event from the same provider, "
                    "competition, and sport"
                )
            result = record_market_quote(connection, normalized, commit=False)
            if result["inserted"]:
                inserted += 1
            else:
                replayed += 1
        connection.commit()
    except (KeyError, TypeError, ValueError) as error:
        connection.rollback()
        raise HTTPException(status_code=422, detail=str(error))
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

    return {
        "status": "ingested",
        "received": len(quotes),
        "inserted": inserted,
        "replayed": replayed,
    }


@app.post("/sports/data/ingest/provider-batch")
def ingest_provider_batch(
    payload: dict,
    authorization: str = Header(default=""),
):
    """Atomically ingest event references and their market quotes in one DB transaction."""
    expected_token = os.getenv("SPORTS_MACHINE_INGEST_TOKEN", "")
    if not expected_token:
        raise HTTPException(status_code=503, detail="Provider ingestion is not configured on this deployment.")
    scheme, _, supplied_token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not supplied_token or not hmac.compare_digest(supplied_token, expected_token):
        raise HTTPException(status_code=401, detail="Invalid ingestion credentials.")

    events = payload.get("events") if isinstance(payload, dict) else None
    quotes = payload.get("quotes") if isinstance(payload, dict) else None
    if not isinstance(events, list) or not events:
        raise HTTPException(status_code=422, detail="'events' must be a non-empty list.")
    if not isinstance(quotes, list) or not quotes:
        raise HTTPException(status_code=422, detail="'quotes' must be a non-empty list.")
    if len(events) > 250 or len(quotes) > 250:
        raise HTTPException(status_code=413, detail="A provider batch may contain at most 250 events and 250 quotes.")

    connection = connect_sports_market_db()
    events_inserted = events_replayed = quotes_inserted = quotes_replayed = 0
    try:
        # Validate the batch once and check references in bulk. The old loop
        # performed one database SELECT for every quote, then each insert helper
        # performed another SELECT just to return an ID the API never uses.
        normalized_events = [validate_event_payload(event) for event in events]
        normalized_quotes = [validate_market_quote(quote) for quote in quotes]
        supplied_event_keys = {
            (event["event_id"], event["competition_id"], event["sport"], event["provider"])
            for event in normalized_events
        }
        referenced_event_keys = {
            (quote["event_id"], quote["competition_id"], quote["sport"], quote["provider"])
            for quote in normalized_quotes
        }
        for event_key in sorted(referenced_event_keys - supplied_event_keys):
            matching_event = connection.execute(
                """SELECT 1 FROM sport_event_observations
                WHERE event_id = ? AND competition_id = ? AND sport = ? AND provider = ?
                LIMIT 1""",
                event_key,
            ).fetchone()
            if matching_event is None:
                raise ValueError("quote must reference an event included in this provider batch or already ingested")

        for event in normalized_events:
            result = record_event(connection, event, commit=False, return_id=False)
            if result["inserted"]:
                events_inserted += 1
            else:
                events_replayed += 1
        for quote in normalized_quotes:
            result = record_market_quote(connection, quote, commit=False, return_id=False)
            if result["inserted"]:
                quotes_inserted += 1
            else:
                quotes_replayed += 1
        connection.commit()
    except (KeyError, TypeError, ValueError) as error:
        connection.rollback()
        raise HTTPException(status_code=422, detail=str(error))
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

    return {
        "status": "ingested",
        "events_received": len(events),
        "events_inserted": events_inserted,
        "events_replayed": events_replayed,
        "quotes_received": len(quotes),
        "quotes_inserted": quotes_inserted,
        "quotes_replayed": quotes_replayed,
    }


@app.get("/sports/data/health")
def sports_data_health():
    connection = connect_sports_market_db()
    try:
        return storage_report(connection)
    finally:
        connection.close()


@app.get("/sports/data/events/{event_id}/movement")
def sports_event_market_movement(
    event_id: str,
    market: str = None,
    selection: str = None,
    bookmaker: str = None,
    point: str = None,
    limit: int = 5000,
):
    connection = connect_sports_market_db()
    try:
        try:
            quotes = list_market_quotes(
                connection, event_id, market=market, limit=limit,
                include_payload=False,
            )
            if selection is not None:
                quotes = [row for row in quotes if row["selection"] == selection]
            if bookmaker is not None:
                quotes = [row for row in quotes if row["bookmaker"] == bookmaker]
            if point is not None:
                quotes = [row for row in quotes if row["point"] == point]
            return summarize_market_movement(quotes)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error))
    finally:
        connection.close()


@app.get("/sports/data/results/candidates")
def sports_result_candidates(
    days_back: int = 3,
    limit: int = 1000,
    authorization: str = Header(default=""),
):
    """Return recent past fixtures for authenticated final-score matching."""
    expected_token = os.getenv("SPORTS_MACHINE_INGEST_TOKEN", "")
    scheme, _, supplied_token = authorization.partition(" ")
    if not expected_token:
        raise HTTPException(status_code=503, detail="Result ingestion is not configured.")
    if scheme.lower() != "bearer" or not supplied_token or not hmac.compare_digest(supplied_token, expected_token):
        raise HTTPException(status_code=401, detail="Invalid ingestion credentials.")
    if not isinstance(days_back, int) or isinstance(days_back, bool) or not 1 <= days_back <= 7:
        raise HTTPException(status_code=422, detail="days_back must be between 1 and 7")
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 5000:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 5000")

    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=14)).isoformat()
    connection = connect_sports_market_db()
    try:
        observations = list_recent_event_observations(connection, cutoff, limit=5000)
        candidates = []
        earliest = now - timedelta(days=days_back)
        for item in observations:
            event = item.get("event") or {}
            raw_start = event.get("start_time")
            try:
                start = datetime.fromisoformat(str(raw_start).replace("Z", "+00:00"))
            except (TypeError, ValueError):
                continue
            if start.tzinfo is None or start.utcoffset() is None:
                continue
            start = start.astimezone(timezone.utc)
            if earliest <= start <= now:
                candidates.append(item)
        candidates.sort(key=lambda item: item.get("event", {}).get("start_time", ""), reverse=True)
        selected = candidates[:limit]
        return {
            "status": "ready",
            "generated_at": now.isoformat(),
            "days_back": days_back,
            "total_events": len(candidates),
            "returned_events": len(selected),
            "events": selected,
        }
    finally:
        connection.close()


@app.post("/sports/data/ingest/results")
def ingest_sports_event_results(
    payload: dict,
    authorization: str = Header(default=""),
):
    """Authenticated, bounded, idempotent ingestion of source-attributed final scores."""
    expected_token = os.getenv("SPORTS_MACHINE_INGEST_TOKEN", "")
    scheme, _, supplied_token = authorization.partition(" ")
    if not expected_token:
        raise HTTPException(status_code=503, detail="Result ingestion is not configured.")
    if scheme.lower() != "bearer" or not supplied_token or not hmac.compare_digest(supplied_token, expected_token):
        raise HTTPException(status_code=401, detail="Invalid ingestion credentials.")

    results = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(results, list) or not results:
        raise HTTPException(status_code=422, detail="'results' must be a non-empty list.")
    if len(results) > 250:
        raise HTTPException(status_code=413, detail="A result batch may contain at most 250 results.")

    connection = connect_sports_market_db()
    inserted = replayed = 0
    try:
        for result in results:
            if not isinstance(result, dict):
                raise ValueError("each result must be an object")
            matching_event = connection.execute(
                """SELECT 1 FROM sport_event_observations
                WHERE event_id = ? AND competition_id = ? AND sport = ?
                LIMIT 1""",
                (
                    str(result.get("event_id", "")),
                    str(result.get("competition_id", "")),
                    str(result.get("sport", "")),
                ),
            ).fetchone()
            if matching_event is None:
                raise ValueError("result must reference a known event with matching competition and sport")
            outcome = record_event_result(connection, result, commit=False)
            if outcome["inserted"]:
                inserted += 1
            else:
                replayed += 1
        connection.commit()
    except (KeyError, TypeError, ValueError) as error:
        connection.rollback()
        raise HTTPException(status_code=422, detail=str(error))
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

    return {
        "status": "ingested",
        "received": len(results),
        "inserted": inserted,
        "replayed": replayed,
    }


@app.get("/sports/data/results/coverage")
def sports_event_results_coverage():
    connection = connect_sports_market_db()
    try:
        return result_coverage_report(connection)
    finally:
        connection.close()


@app.get("/sports/data/results/{event_id}")
def sports_event_results(event_id: str, limit: int = 20):
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 100")
    connection = connect_sports_market_db()
    try:
        results = list_event_results(connection, event_id, limit=limit)
        return {"event_id": event_id, "result_count": len(results), "results": results}
    finally:
        connection.close()


@app.get("/sports/data/coverage")
def sports_data_coverage():
    connection = connect_sports_market_db()
    try:
        return provider_coverage_report(connection)
    finally:
        connection.close()


@app.get("/sports/predictions/upcoming")
def sports_independent_predictions(
    sport: str = None,
    competition_id: str = None,
    horizon_hours: int = 72,
    limit: int = 100,
):
    """Predict upcoming event outcomes from prior results, without reading odds."""
    if not isinstance(horizon_hours, int) or isinstance(horizon_hours, bool) or not 1 <= horizon_hours <= 336:
        raise HTTPException(status_code=422, detail="horizon_hours must be between 1 and 336")
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 500:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 500")
    normalized_sport = sport.strip().lower() if isinstance(sport, str) and sport.strip() else None
    normalized_competition = competition_id.strip().lower() if isinstance(competition_id, str) and competition_id.strip() else None
    if normalized_sport and get_sport(normalized_sport) is None:
        raise HTTPException(status_code=422, detail="unknown sport")
    if normalized_competition and get_competition(normalized_competition) is None:
        raise HTTPException(status_code=422, detail="unknown competition_id")
    if normalized_competition and normalized_sport and get_competition(normalized_competition)["sport"] != normalized_sport:
        raise HTTPException(status_code=422, detail="competition does not belong to requested sport")

    now = datetime.now(timezone.utc)
    observation_cutoff = (now - timedelta(hours=336)).isoformat()
    connection = connect_sports_market_db()
    try:
        observations = list_recent_event_observations(connection, observation_cutoff, limit=5000)
        upcoming = []
        horizon_end = now + timedelta(hours=horizon_hours)
        for item in observations:
            event = item.get("event") or {}
            if event.get("status") != "scheduled":
                continue
            if normalized_sport and event.get("sport") != normalized_sport:
                continue
            if normalized_competition and event.get("competition_id") != normalized_competition:
                continue
            try:
                kickoff = datetime.fromisoformat(str(event.get("start_time")).replace("Z", "+00:00"))
            except (TypeError, ValueError):
                continue
            if kickoff.tzinfo is None or kickoff.utcoffset() is None:
                continue
            kickoff = kickoff.astimezone(timezone.utc)
            if now < kickoff <= horizon_end:
                upcoming.append(event)
        upcoming.sort(key=lambda event: event.get("start_time", ""))
        upcoming = upcoming[:limit]
        prediction_competitions = {
            (str(event.get("sport") or "").strip().lower(),
             str(event.get("competition_id") or "").strip().lower())
            for event in upcoming
        }
        results = list_event_results_for_competitions(
            connection, prediction_competitions, limit_per_competition=5000
        )
        predictions = predict_upcoming_events(upcoming, results)
        available = sum(1 for item in predictions if item["prediction"]["status"] == "prediction_available")
        return {
            "status": "completed",
            "model_version": "independent_elo_v1",
            "prediction_source": "historical_results_only",
            "bookmaker_odds_used": False,
            "market_quotes_used": False,
            "horizon_hours": horizon_hours,
            "events_found": len(upcoming),
            "predictions_available": available,
            "insufficient_history": len(predictions) - available,
            "results_loaded": len(results),
            "predictions": predictions,
            "warning": "Experimental Elo baseline; not validated for betting decisions. Market price comparison is a separate downstream step.",
        }
    finally:
        connection.close()


@app.get("/sports/predictions/validation")
def sports_independent_prediction_validation(
    sport: str = None,
    competition_id: str = None,
    limit_per_competition: int = 5000,
    include_football_totals: bool = True,
):
    """Evaluate independent predictions chronologically against stored results."""
    if not isinstance(limit_per_competition, int) or isinstance(limit_per_competition, bool) or not 1 <= limit_per_competition <= 5000:
        raise HTTPException(status_code=422, detail="limit_per_competition must be between 1 and 5000")
    normalized_sport = sport.strip().lower() if isinstance(sport, str) and sport.strip() else None
    normalized_competition = competition_id.strip().lower() if isinstance(competition_id, str) and competition_id.strip() else None
    if normalized_sport and get_sport(normalized_sport) is None:
        raise HTTPException(status_code=422, detail="unknown sport")
    if normalized_competition and get_competition(normalized_competition) is None:
        raise HTTPException(status_code=422, detail="unknown competition_id")
    if normalized_competition and normalized_sport and get_competition(normalized_competition)["sport"] != normalized_sport:
        raise HTTPException(status_code=422, detail="competition does not belong to requested sport")

    connection = connect_sports_market_db()
    try:
        coverage = result_coverage_report(connection)
        competitions = {
            (str(item.get("sport") or "").strip().lower(),
             str(item.get("competition_id") or "").strip().lower())
            for item in coverage.get("by_sport_competition_provider", [])
            if (not normalized_sport or item.get("sport") == normalized_sport)
            and (not normalized_competition or item.get("competition_id") == normalized_competition)
        }
        results = list_event_results_for_competitions(
            connection, competitions, limit_per_competition=limit_per_competition
        ) if competitions else []
        report = evaluate_walk_forward(results)
        totals_by_line = {}
        if include_football_totals and any(sport_id == "football" for sport_id, _ in competitions):
            evaluated_totals = evaluate_football_totals_walk_forward_many(
                results, lines=(0.5, 1.5, 2.5, 3.5, 4.5)
            )
            totals_by_line = {
                "over_" + str(line).replace(".", "_"): evaluated_totals[line]
                for line in (0.5, 1.5, 2.5, 3.5, 4.5)
            }
        report["football_totals_by_line"] = totals_by_line
        # Preserve the original response field for existing clients.
        report["football_totals_over_2_5"] = totals_by_line.get("over_2_5")
        return {
            **report,
            "sport_filter": normalized_sport,
            "competition_filter": normalized_competition,
            "competitions_loaded": len(competitions),
            "results_loaded": len(results),
            "validation_scope": "stored_completed_results_only",
        }
    finally:
        connection.close()


@app.get("/sports/intelligence/events")
def sports_intelligence_events(
    sport: str = None,
    competition_id: str = None,
    horizon_hours: int = 72,
    max_quote_age_minutes: int = 15,
    limit: int = 50,
    offset: int = 0,
    as_of: str = None,
):
    if not isinstance(horizon_hours, int) or isinstance(horizon_hours, bool) or not 1 <= horizon_hours <= 336:
        raise HTTPException(status_code=422, detail="horizon_hours must be between 1 and 336")
    if not isinstance(max_quote_age_minutes, int) or isinstance(max_quote_age_minutes, bool) or not 1 <= max_quote_age_minutes <= 1440:
        raise HTTPException(status_code=422, detail="max_quote_age_minutes must be between 1 and 1440")
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 100")
    if not isinstance(offset, int) or isinstance(offset, bool) or not 0 <= offset <= 2000:
        raise HTTPException(status_code=422, detail="offset must be between 0 and 2000")
    normalized_sport = sport.strip().lower() if isinstance(sport, str) and sport.strip() else None
    normalized_competition = competition_id.strip().lower() if isinstance(competition_id, str) and competition_id.strip() else None
    if normalized_sport and get_sport(normalized_sport) is None:
        raise HTTPException(status_code=422, detail="unknown sport")
    if normalized_competition and get_competition(normalized_competition) is None:
        raise HTTPException(status_code=422, detail="unknown competition_id")
    if normalized_competition and normalized_sport and get_competition(normalized_competition)["sport"] != normalized_sport:
        raise HTTPException(status_code=422, detail="competition does not belong to requested sport")

    if as_of is None:
        now = datetime.now(timezone.utc)
    else:
        try:
            parsed_as_of = datetime.fromisoformat(as_of.replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError):
            raise HTTPException(status_code=422, detail="as_of must be a timezone-aware ISO-8601 timestamp")
        if parsed_as_of.tzinfo is None or parsed_as_of.utcoffset() is None:
            raise HTTPException(status_code=422, detail="as_of must be a timezone-aware ISO-8601 timestamp")
        now = parsed_as_of.astimezone(timezone.utc)
    observation_cutoff = (now - timedelta(hours=336)).isoformat()
    where = ["observed_at >= ?", "observed_at <= ?"]
    params = [observation_cutoff, now.isoformat()]
    if normalized_sport:
        where.append("sport = ?")
        params.append(normalized_sport)
    if normalized_competition:
        where.append("competition_id = ?")
        params.append(normalized_competition)
    params.append(2000)

    connection = connect_sports_market_db()
    try:
        rows = connection.execute(
            f"""
            SELECT event_id, competition_id, sport, provider, observed_at, payload_json
            FROM (
                SELECT event_id, competition_id, sport, provider, observed_at, payload_json,
                       ROW_NUMBER() OVER (
                           PARTITION BY event_id
                           ORDER BY observed_at DESC, id DESC
                       ) AS observation_rank
                FROM sport_event_observations
                WHERE {" AND ".join(where)}
            ) latest
            WHERE observation_rank = 1
            ORDER BY observed_at DESC
            LIMIT ?
            """,
            tuple(params),
        ).fetchall()

        candidates = []
        for row in rows:
            try:
                event = validate_event_payload(json.loads(row["payload_json"]))
                if event["status"] not in {"scheduled", "live"}:
                    continue
                kickoff = datetime.fromisoformat(event["start_time"]).astimezone(timezone.utc)
                if event["status"] == "scheduled" and not (now < kickoff <= now + timedelta(hours=horizon_hours)):
                    continue
                if event["status"] == "live" and kickoff < now - timedelta(hours=8):
                    continue
                candidates.append((kickoff, event, row["observed_at"], row["provider"]))
            except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                continue

        candidates.sort(key=lambda item: item[0])
        # Avoid allowing a single high-volume sport to consume the whole
        # intelligence page. Preserve chronological order within each sport,
        # then round-robin across the sports that actually have upcoming events.
        by_sport = {}
        for candidate in candidates:
            by_sport.setdefault(candidate[1]["sport"], []).append(candidate)
        sport_order = sorted(by_sport)
        balanced_candidates = []
        round_index = 0
        while len(balanced_candidates) < len(candidates):
            added_in_round = False
            for sport_name in sport_order:
                sport_events = by_sport[sport_name]
                if round_index < len(sport_events):
                    balanced_candidates.append(sport_events[round_index])
                    added_in_round = True
            if not added_in_round:
                break
            round_index += 1

        available_events = len(candidates)
        page_candidates = balanced_candidates[offset:offset + limit]
        results = []
        for _, event, observed_at, observation_provider in page_candidates:
            quotes = list_market_quotes(
                connection, event["event_id"], limit=2000, include_payload=False
            )
            analysis = summarize_event_market_intelligence(
                event, quotes, now=now, max_age_minutes=max_quote_age_minutes
            )
            analysis["event"]["latest_observation_at"] = observed_at
            analysis["event"]["latest_observation_provider"] = observation_provider
            results.append(analysis)

        return {
            "generated_at": now.isoformat(),
            "filters": {
                "sport": normalized_sport,
                "competition_id": normalized_competition,
                "horizon_hours": horizon_hours,
                "max_quote_age_minutes": max_quote_age_minutes,
                "limit": limit,
                "offset": offset,
                "as_of": now.isoformat(),
                "sort_policy": "round_robin_by_sport_then_kickoff",
            },
            "total_events": available_events,
            "returned_events": len(results),
            "next_offset": offset + len(results) if offset + len(results) < available_events else None,
            "events": results,
            "warning": "Market intelligence is descriptive; it is not an independently validated prediction service.",
        }
    finally:
        connection.close()


@app.get("/sports/intelligence/events/{event_id}")
def sports_event_intelligence(event_id: str, max_quote_age_minutes: int = 15):
    if not isinstance(max_quote_age_minutes, int) or isinstance(max_quote_age_minutes, bool) or not 1 <= max_quote_age_minutes <= 1440:
        raise HTTPException(status_code=422, detail="max_quote_age_minutes must be between 1 and 1440")
    connection = connect_sports_market_db()
    try:
        observations = list_event_observations(connection, event_id, limit=1)
        if not observations:
            raise HTTPException(status_code=404, detail="event not found")
        try:
            event = validate_event_payload(json.loads(observations[0]["payload_json"]))
            quotes = list_market_quotes(
                connection, event_id, limit=2000, include_payload=False
            )
            result = summarize_event_market_intelligence(
                event, quotes, max_age_minutes=max_quote_age_minutes
            )
            result["event"]["latest_observation_at"] = observations[0]["observed_at"]
            result["event"]["latest_observation_provider"] = observations[0]["provider"]
            return result
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
            raise HTTPException(status_code=422, detail=str(error))
    finally:
        connection.close()


@app.get("/sports/data/events/{event_id}/observations")
def sports_event_observations(event_id: str, limit: int = 100):
    connection = connect_sports_market_db()
    try:
        try:
            return list_event_observations(connection, event_id, limit=limit)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error))
    finally:
        connection.close()


@app.get("/sports/data/events/{event_id}/quotes")
def sports_event_quotes(event_id: str, market: str = None, limit: int = 500):
    connection = connect_sports_market_db()
    try:
        try:
            return list_market_quotes(
                connection, event_id, market=market, limit=limit
            )
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error))
    finally:
        connection.close()


@app.get("/sports/coverage")
def sports_coverage():
    return coverage_report()


@app.get("/sports/competitions")
def sports_competitions(sport: str = None, status: str = None):
    try:
        return list_competitions(sport=sport, status=status)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))


@app.get("/sports/competitions/{competition_id}")
def sports_competition_detail(competition_id: str):
    competition = get_competition(competition_id)
    if competition is None:
        raise HTTPException(status_code=404, detail="Unknown competition")
    return competition


@app.get("/sports/{sport_id}")
def sports_detail(sport_id: str):
    sport = get_sport(sport_id)
    if sport is None:
        raise HTTPException(status_code=404, detail="Unknown sport")
    return {"id": sport_id.strip().lower(), **sport}


@app.post("/sports/contracts/competition-mapping/validate")
def validate_sports_competition_mapping(mapping: dict):
    try:
        return validate_competition_mapping(mapping)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))


@app.post("/sports/contracts/event/validate")
def validate_sports_event(event: dict):
    try:
        return validate_event_payload(event)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))


@app.post("/slips/football/build")
def build_football_slip_proposals(request: dict):
    """Build explainable football WIN proposals from approved daily picks.

    The builder never forces selections: BAD/UNKNOWN days and unqualified
    pools return no slips. This endpoint proposes only; it never places bets.
    """
    from datetime import date
    rows = request.get("picks")
    if not isinstance(rows, list):
        raise HTTPException(status_code=422, detail="'picks' must be a list of approved daily pick rows.")
    today = request.get("today") or date.today().isoformat()
    if not isinstance(today, str):
        raise HTTPException(status_code=422, detail="'today' must be an ISO date string.")
    try:
        slips = build_football_slips(rows, today)
    except (KeyError, TypeError, ValueError) as error:
        raise HTTPException(status_code=422, detail=str(error))
    odds_target = [item for item in slips if item["type"] == "odds_target"]
    exact_ten = [item for item in slips if item["type"] == "exact_ten"]
    return {
        "status": "proposed" if slips else "no_qualifying_slips",
        "date": today,
        "input_pick_count": len(rows),
        "eligible_slip_count": len(slips),
        "counts": {
            "odds_target": {"generated": len(odds_target), "target": 10, "combined_odds_range": [2.50, 3.00]},
            "exact_ten": {"generated": len(exact_ten), "target": 10, "legs_per_slip": 10},
        },
        "slips": [
            {
                "slip_number": index,
                "type": item["type"],
                "leg_count": len(item["legs"]),
                "combined_odds": round(item["odds"], 4),
                "estimated_win_probability": round(item["prob"], 6),
                "estimated_expected_value": round(item["ev"], 4),
                "risk": item["risk"],
                "correlation": item["correlation"],
                "weakest_leg": item["weak"],
                "legs": item["legs"],
                "approval_required": True,
                "automated_bet_placement": False,
            }
            for index, item in enumerate(slips, 1)
        ],
        "warning": "Probability products assume independence across fixtures and are estimates, not guarantees. No slip is forced when evidence or qualification is insufficient.",
    }


@app.get("/slips/settlement/readiness")
def get_slip_settlement_readiness():
    """Report required settlement configuration without exposing secrets or making requests."""
    raw_mappings = os.getenv("THE_ODDS_API_MAPPINGS", "")
    mapping_count = 0
    mapping_status = "not_configured"
    if raw_mappings:
        try:
            mappings = json.loads(raw_mappings)
            if isinstance(mappings, list):
                mapping_count = sum(1 for item in mappings if isinstance(item, dict))
                mapping_status = "configured" if mapping_count else "empty"
            else:
                mapping_status = "invalid_shape"
        except (TypeError, ValueError):
            mapping_status = "invalid_json"
    persistent_database_url = bool(
        os.getenv("SPORTS_MARKET_DATABASE_URL") or os.getenv("DATABASE_URL")
    )
    return {
        "status": "ready" if persistent_database_url and os.getenv("SPORTS_MACHINE_INGEST_TOKEN") else "configuration_required",
        "storage_backend": "postgres" if persistent_database_url else "local_sqlite",
        "durable_storage_configured": persistent_database_url,
        "ingestion_token_configured": bool(os.getenv("SPORTS_MACHINE_INGEST_TOKEN")),
        "the_odds_api_key_configured": bool(os.getenv("THE_ODDS_API_KEY")),
        "the_odds_api_mappings": {"status": mapping_status, "count": mapping_count},
        "espn_competition_mapping_count": len(ESPN_LEAGUES),
        "automated_settlement_schedule_enabled": False,
        "external_score_requests_made": False,
        "note": "Configuration presence only; this endpoint does not test database connectivity, provider credentials, feed availability, or settlement accuracy.",
    }


@app.post("/slips/settlement/espn/{sport_key}")
def ingest_espn_slip_settlements(
    sport_key: str,
    days_from: int = 3,
    authorization: str = Header(default=""),
):
    """Fetch one explicitly mapped ESPN scoreboard and settle supported winner legs."""
    expected_token = os.getenv("SPORTS_MACHINE_INGEST_TOKEN", "")
    scheme, _, supplied_token = (authorization or "").partition(" ")
    if not expected_token:
        raise HTTPException(status_code=503, detail="Result ingestion is not configured.")
    if (scheme.lower() != "bearer" or not supplied_token
            or not hmac.compare_digest(supplied_token, expected_token)):
        raise HTTPException(status_code=401, detail="Invalid ingestion credentials.")
    if sport_key not in ESPN_LEAGUES:
        raise HTTPException(status_code=422, detail="No ESPN mapping exists for this sport key.")
    if isinstance(days_from, bool) or not 1 <= days_from <= 3:
        raise HTTPException(status_code=422, detail="days_from must be between 1 and 3.")
    try:
        feed = fetch_espn_scores(sport_key=sport_key, days_from=days_from)
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"ESPN result feed unavailable: {error}")
    connection = connect_sports_market_db()
    try:
        return settle_from_espn_feed(connection, feed)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    finally:
        connection.close()


@app.post("/slips/settlement/odds-api/{competition_id}")
def ingest_odds_api_slip_settlements(
    competition_id: str,
    days_from: int = 3,
    authorization: str = Header(default=""),
):
    """Fetch one explicitly mapped The Odds API score feed and settle supported ledger legs."""
    expected_token = os.getenv("SPORTS_MACHINE_INGEST_TOKEN", "")
    scheme, _, supplied_token = (authorization or "").partition(" ")
    if not expected_token:
        raise HTTPException(status_code=503, detail="Result ingestion is not configured.")
    if (scheme.lower() != "bearer" or not supplied_token
            or not hmac.compare_digest(supplied_token, expected_token)):
        raise HTTPException(status_code=401, detail="Invalid ingestion credentials.")
    if isinstance(days_from, bool) or not 1 <= days_from <= 3:
        raise HTTPException(status_code=422, detail="days_from must be between 1 and 3.")
    raw_mappings = os.getenv("THE_ODDS_API_MAPPINGS", "")
    if not raw_mappings:
        raise HTTPException(status_code=503, detail="THE_ODDS_API_MAPPINGS is not configured.")
    try:
        mappings = json.loads(raw_mappings)
    except (TypeError, ValueError):
        raise HTTPException(status_code=503, detail="THE_ODDS_API_MAPPINGS is invalid JSON.")
    if not isinstance(mappings, list):
        raise HTTPException(status_code=503, detail="THE_ODDS_API_MAPPINGS must be a JSON list.")
    matches = [item for item in mappings if isinstance(item, dict)
               and str(item.get("competition_id") or "").strip().lower() == competition_id.strip().lower()]
    if len(matches) != 1:
        raise HTTPException(status_code=422, detail="Competition must have exactly one explicit provider mapping.")
    mapping = matches[0]
    try:
        adapter = TheOddsApi()
        feed = adapter.fetch_scores(
            sport_key=str(mapping.get("provider_sport_key") or ""), days_from=days_from
        )
    except ProviderConfigurationError:
        raise HTTPException(status_code=503, detail="The Odds API credentials are not configured.")
    except (ProviderRequestError, ValueError) as error:
        raise HTTPException(status_code=502, detail=f"The Odds API score feed unavailable: {error}")
    feed.setdefault(
        "source_url",
        f"{ODDS_API_BASE_URL}/sports/{mapping.get('provider_sport_key')}/scores/",
    )
    connection = connect_sports_market_db()
    try:
        try:
            return settle_from_odds_api_feed(connection, feed, mapping=mapping)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error))
    finally:
        connection.close()


@app.post("/slips/settlement/observations")
def ingest_slip_leg_result_observation(
    payload: dict,
    authorization: str = Header(default=""),
):
    """Ingest a normalized result observation from an authenticated trusted adapter."""
    expected_token = os.getenv("SPORTS_MACHINE_INGEST_TOKEN", "")
    scheme, _, supplied_token = (authorization or "").partition(" ")
    if not expected_token:
        raise HTTPException(status_code=503, detail="Result ingestion is not configured.")
    if (scheme.lower() != "bearer" or not supplied_token
            or not hmac.compare_digest(supplied_token, expected_token)):
        raise HTTPException(status_code=401, detail="Invalid ingestion credentials.")
    required = ("leg_id", "outcome", "source", "source_url", "observed_at", "evidence_reference")
    if any(not isinstance(payload.get(key), str) or not payload[key].strip() for key in required):
        raise HTTPException(status_code=422, detail="All result evidence fields are required.")
    if not payload["source_url"].startswith("https://"):
        raise HTTPException(status_code=422, detail="source_url must use HTTPS.")
    connection = connect_sports_market_db()
    try:
        try:
            result = record_leg_result_observation(
                connection,
                leg_id=payload["leg_id"],
                outcome=payload["outcome"].strip().lower(),
                source=payload["source"],
                source_url=payload["source_url"],
                observed_at=payload["observed_at"],
                evidence_reference=payload["evidence_reference"],
                verified=True,
            )
            return {
                "status": "recorded" if result["inserted"] else "already_recorded",
                **result,
                "note": "The authenticated adapter attested that the referenced source supports this normalized outcome. Conflicting observations remain disputed.",
            }
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error))
    finally:
        connection.close()


@app.get("/slips/settlement")
def get_slip_settlement_report():
    """Return verified multi-sport slip outcomes; proposals never count as wins."""
    connection = connect_sports_market_db()
    try:
        return slip_ledger_report(connection)
    finally:
        connection.close()


@app.get("/slips/settlement/{slip_id}")
def get_one_slip_settlement(slip_id: str):
    """Return leg-by-leg evidence status for one immutable proposed slip."""
    connection = connect_sports_market_db()
    try:
        result = get_slip_settlement(connection, slip_id)
        if result is None:
            raise HTTPException(status_code=404, detail="Slip settlement record not found")
        return result
    finally:
        connection.close()


@app.get("/slips/history")
def get_multi_sport_slip_history(limit: int = 20):
    connection = connect_sports_market_db()
    try:
        try:
            snapshots = list_slip_snapshots(connection, limit=limit)
            # The public endpoint exposes archive metadata only; full payloads
            # are available through the Premium endpoint after entitlement checks.
            public_snapshots = [
                {
                    "snapshot_id": item["snapshot_id"],
                    "generated_at": item["generated_at"],
                    "status": item["status"],
                    "slip_count": item["slip_count"],
                }
                for item in snapshots
            ]
            return {"count": len(public_snapshots), "snapshots": public_snapshots}
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error))
    finally:
        connection.close()


@app.get("/slips/history/{snapshot_id}")
def get_multi_sport_slip_snapshot(snapshot_id: str):
    connection = connect_sports_market_db()
    try:
        snapshot = get_slip_snapshot(connection, snapshot_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail="Slip snapshot not found")
        payload = snapshot.get("payload", {})
        payload["slips"] = payload.get("slips", [])[:1]
        payload["candidate_pool"] = payload.get("candidate_pool", [])[:3]
        payload["preview"] = True
        payload["premium_access_required_for_full_feed"] = True
        return {**snapshot, "payload": payload}
    finally:
        connection.close()


def _slip_has_validated_independent_model(slip):
    """Require every leg to carry a registry-approved independent probability."""
    legs = slip.get("legs") if isinstance(slip, dict) else None
    if not isinstance(legs, list) or len(legs) not in (2, 3):
        return False
    for leg in legs:
        if not isinstance(leg, dict) or leg.get("probability_source") != "independent_model":
            return False
        probability = leg.get("model_probability")
        if (
            isinstance(probability, bool)
            or not isinstance(probability, (int, float))
            or not 0 < float(probability) < 1
        ):
            return False
        if get_validated_market_model(
            leg.get("model_version"),
            leg.get("sport"),
            leg.get("competition_id"),
            leg.get("market"),
        ) is None:
            return False
    return True


@app.get("/slips/automatic")
def build_automatic_multi_sport_slip_proposals(
    max_quote_age_minutes: int = 15,
    horizon_hours: int = 72,
    min_bookmakers: int = 3,
    min_combined_odds: float = 2.50,
    max_combined_odds: float = 20.00,
    sports: str = None,
    markets: str = None,
    preview: bool = True,
    authorization: str = Header(default=""),
):
    """Build public previews; the full internal feed requires the service bearer token."""
    if not preview:
        expected_token = os.getenv("SPORTS_MACHINE_INGEST_TOKEN", "")
        scheme, _, supplied_token = (authorization or "").partition(" ")
        if not expected_token:
            raise HTTPException(status_code=503, detail="Internal slip feed is not configured.")
        if (scheme.lower() != "bearer" or not supplied_token
                or not hmac.compare_digest(supplied_token, expected_token)):
            raise HTTPException(status_code=401, detail="A valid internal bearer token is required for the full slip feed.")
    connection = connect_sports_market_db()
    try:
        try:
            selected_sports = (
                [item.strip().lower() for item in sports.split(",") if item.strip()]
                if sports else None
            )
            selected_markets = (
                [item.strip().lower() for item in markets.split(",") if item.strip()]
                if markets else None
            )
            result = build_multi_sport_slips(
                connection,
                max_quote_age_minutes=max_quote_age_minutes,
                horizon_hours=horizon_hours,
                min_bookmakers=min_bookmakers,
                min_combined_odds=min_combined_odds,
                max_combined_odds=max_combined_odds,
                sports=selected_sports,
                allowed_markets=selected_markets,
            )
            result = apply_daily_slip_cap(connection, result, target=10)
            require_validated_model = (
                os.getenv("REQUIRE_VALIDATED_MODEL_FOR_PUBLICATION", "false").strip().lower() == "true"
            )
            if require_validated_model:
                original_slips = result.get("slips", [])
                if original_slips:
                    valid_slips = [
                        slip for slip in original_slips
                        if _slip_has_validated_independent_model(slip)
                    ]
                    rejected = len(original_slips) - len(valid_slips)
                    result["slips"] = valid_slips
                    result["eligible_slip_count"] = len(valid_slips)
                    gate_status = "passed" if valid_slips else "blocked_no_validated_independent_model"
                    if not valid_slips:
                        result["status"] = "no_validated_independent_model"
                else:
                    # The daily uniqueness/cap filter may remove otherwise valid
                    # proposals before publication validation. An empty list is
                    # not evidence that the independent model failed validation.
                    valid_slips = []
                    rejected = 0
                    daily_slate = result.get("daily_slate", {})
                    if (
                        daily_slate.get("daily_cap_rejected_duplicate_signature_count", 0)
                        or daily_slate.get("daily_cap_rejected_used_fixture_count", 0)
                    ):
                        gate_status = "no_new_slips_due_to_daily_fixture_uniqueness"
                    elif daily_slate.get("generation_cap_reached"):
                        gate_status = "daily_generation_cap_reached"
                    else:
                        gate_status = "no_slips_to_validate"
                result["model_validation_gate"] = {
                    "required": True,
                    "validated_slips": len(valid_slips),
                    "rejected_unvalidated_slips": rejected,
                    "status": gate_status,
                }
            archive = record_slip_snapshot(connection, result)
            archived_snapshot = get_slip_snapshot(connection, archive["snapshot_id"])
            if archived_snapshot is None:
                raise ValueError("saved slip snapshot could not be reloaded")
            # Snapshot identity deduplicates identical slip sets within one Nairobi day.
            # The same signature on a later local day is a new proposal record.
            ledger_generated_at = archived_snapshot["generated_at"]
            ledger_records = []
            for index, slip in enumerate(result.get("slips", []), 1):
                ledger_records.append(record_proposed_slip(
                    connection,
                    slip_id=f"{archive['snapshot_id']}:{index}",
                    source_snapshot_id=archive["snapshot_id"],
                    generated_at=ledger_generated_at,
                    slip=slip,
                ))
            result["settlement_ledger"] = {
                "recorded_slips": len(ledger_records),
                "new_slips": sum(item["inserted"] for item in ledger_records),
                "status": "recorded" if ledger_records else "no_slips_to_record",
                "note": "Proposal records are immutable; no result is assumed until verified evidence is ingested.",
            }
            result["archive"] = {
                "snapshot_id": archive["snapshot_id"],
                "saved": True,
                "new_snapshot": archive["inserted"],
            }
            # Public desk is a deliberately small preview. Authenticated
            # Premium callers may request the full result after entitlement checks.
            result["total_eligible_slip_count"] = result.get("eligible_slip_count", 0)
            result["total_candidate_count"] = result.get("candidate_count", 0)
            if preview:
                result["slips"] = result.get("slips", [])[:1]
                result["candidate_pool"] = result.get("candidate_pool", [])[:3]
                result["eligible_slip_count"] = len(result["slips"])
                result["candidate_count"] = len(result["candidate_pool"])
                result["preview"] = True
                result["premium_access_required_for_full_feed"] = True
            else:
                result["preview"] = False
                result["premium_access_required_for_full_feed"] = False
            return result
        except (KeyError, TypeError, ValueError) as error:
            raise HTTPException(status_code=422, detail=str(error))
    finally:
        connection.close()


@app.get("/slips/football/automatic")
def build_automatic_football_slip_proposals(
    max_quote_age_minutes: int = 15,
    horizon_hours: int = 72,
    min_bookmakers: int = 3,
    min_combined_odds: float = 2.50,
    max_combined_odds: float = 20.00,
):
    """Build football 1X2 slips through the odds-free validated prediction engine.

    The legacy 1X2-only consensus builder remains available for diagnostics
    internally, but this customer-facing route must use the same exact-scope
    validation gate as the multi-sport builder.
    """
    connection = connect_sports_market_db()
    try:
        try:
            return build_multi_sport_slips(
                connection,
                max_quote_age_minutes=max_quote_age_minutes,
                horizon_hours=horizon_hours,
                min_bookmakers=min_bookmakers,
                min_combined_odds=min_combined_odds,
                max_combined_odds=max_combined_odds,
                sports=["football"],
                allowed_markets=["1x2"],
            )
        except (KeyError, TypeError, ValueError) as error:
            raise HTTPException(status_code=422, detail=str(error))
    finally:
        connection.close()



def _premium_connection():
    connection = connect_sports_market_db()
    premium.initialize_access_store(connection)
    premium_telegram.initialize_telegram_store(connection)
    return connection


def _require_premium_user(connection, authorization):
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(status_code=401, detail="A valid bearer session is required.")
    user = premium.user_for_token(connection, token)
    if user is None:
        raise HTTPException(status_code=401, detail="Session is invalid or expired.")
    return user


def _is_creator_account(user):
    """Check a server-configured creator allowlist; never trust client-supplied roles."""
    configured = os.getenv("CREATOR_EMAILS", "")
    creator_emails = {
        item.strip().lower()
        for item in configured.split(",")
        if item.strip()
    }
    return bool(user and user.get("email", "").strip().lower() in creator_emails)


def _require_active_premium(connection, user):
    if _is_creator_account(user):
        return {"plan_id": "creator", "status": "active", "billing": "complimentary"}
    subscription = premium.active_subscription(connection, user["user_id"])
    if subscription is None:
        raise HTTPException(status_code=403, detail="An active Premium subscription is required.")
    return subscription


@app.post("/auth/register")
def register_premium_account(request: dict):
    connection = _premium_connection()
    try:
        user = premium.register_user(connection, request.get("email"), request.get("password"))
        session = premium.create_session(connection, user["email"], request.get("password"))
        return {"status": "created", **session}
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    finally:
        connection.close()


@app.post("/auth/login")
def login_premium_account(request: dict, client_request: Request):
    connection = _premium_connection()
    email = request.get("email")
    ip_address = client_request.client.host if client_request.client else "unknown"
    try:
        if premium.login_is_rate_limited(connection, email, ip_address):
            raise HTTPException(
                status_code=429,
                detail="Too many sign-in attempts. Please wait 15 minutes before trying again.",
                headers={"Retry-After": "900"},
            )
        try:
            session = premium.create_session(connection, email, request.get("password"))
        except ValueError as error:
            premium.record_login_failure(connection, email, ip_address)
            raise HTTPException(status_code=401, detail=str(error))
        premium.clear_login_failures(connection, email)
        return session
    finally:
        connection.close()


@app.post("/auth/logout")
def logout_premium_account(authorization: str = Header(default="")):
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(status_code=401, detail="A valid bearer session is required.")
    connection = _premium_connection()
    try:
        if not premium.revoke_session(connection, token):
            raise HTTPException(status_code=401, detail="Session is invalid or already signed out.")
        return {"status": "signed_out"}
    finally:
        connection.close()


@app.get("/auth/me")
def premium_account_me(authorization: str = Header(default="")):
    connection = _premium_connection()
    try:
        user = _require_premium_user(connection, authorization)
        subscription = premium.active_subscription(connection, user["user_id"])
        creator = _is_creator_account(user)
        return {
            "user": user,
            "creator": creator,
            "premium_active": creator or subscription is not None,
            "subscription": ({"plan_id": "creator", "status": "active", "billing": "complimentary"} if creator else subscription),
            "renewal_available": False if creator else premium.renewal_window_open(connection, user["user_id"]),
        }
    finally:
        connection.close()


@app.get("/billing/plans")
def billing_plans():
    try:
        price = premium.premium_monthly_price()
        configured = True
    except RuntimeError:
        price = None
        configured = False
    return {
        "plans": [{
            "id": "premium_monthly",
            "name": "Sports Machine Premium",
            "billing_period_days": 30,
            "currency": "KES",
            "price": price,
            "purchase_enabled": configured and premium.daraja_is_configured(),
        }],
        "payment_method": "M-Pesa STK Push",
        "note": "Payment activation requires server-side Daraja status verification.",
    }


@app.post("/billing/mpesa/stk-push")
def start_premium_mpesa_payment(
    request: dict,
    authorization: str = Header(default=""),
):
    connection = _premium_connection()
    payment_id = None
    try:
        user = _require_premium_user(connection, authorization)
        if _is_creator_account(user):
            raise HTTPException(status_code=403, detail="Creator access is complimentary; no payment is required.")
        if not premium.renewal_window_open(connection, user["user_id"]):
            raise HTTPException(
                status_code=409,
                detail="Renewal opens during the final seven days of your current paid period.",
            )
        pending = premium.pending_payment_for_user(connection, user["user_id"])
        if pending:
            raise HTTPException(
                status_code=409,
                detail="A payment is already pending for this account. Check its status before starting another.",
            )
        try:
            amount = premium.premium_monthly_price()
            phone = premium.normalize_ke_phone(request.get("phone_number"))
        except RuntimeError as error:
            raise HTTPException(status_code=503, detail=str(error))
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error))
        payment_id = premium.create_payment(connection, user["user_id"], amount, phone)
        try:
            result = premium.initiate_stk_push(phone, amount, payment_id)
        except Exception:
            connection.execute(
                "UPDATE premium_payments SET status = 'failed', result_description = ?, updated_at = ? WHERE payment_id = ?",
                ("Daraja could not initiate the payment request.", premium._stamp(), payment_id),
            )
            connection.commit()
            raise HTTPException(
                status_code=503,
                detail="M-Pesa payment could not be started. No Premium access was granted.",
            )
        premium._update_payment(
            connection, payment_id, status="pending",
            merchant_request_id=result.get("merchant_request_id"),
            checkout_request_id=result.get("checkout_request_id"),
            result_description="STK Push accepted; awaiting customer confirmation and Daraja verification.",
        )
        return {
            "status": "pending",
            "payment_id": payment_id,
            "amount_kes": amount,
            "phone_number": phone,
            "message": result.get("customer_message"),
            "note": "Access is granted only after the Daraja callback and server-side status query confirm payment.",
        }
    finally:
        connection.close()


@app.post("/billing/mpesa/callback")
def receive_premium_mpesa_callback(payload: dict):
    connection = _premium_connection()
    try:
        result = premium.process_stk_callback(connection, payload)
        return {"ResultCode": 0, "ResultDesc": "Callback received.", "payment_status": result["status"]}
    finally:
        connection.close()


@app.get("/billing/payments/{payment_id}")
def premium_payment_status(payment_id: str, authorization: str = Header(default="")):
    connection = _premium_connection()
    try:
        user = _require_premium_user(connection, authorization)
        payment = premium.payment_for_user(connection, payment_id, user["user_id"])
        if payment is None:
            raise HTTPException(status_code=404, detail="Payment not found.")
        return payment
    finally:
        connection.close()


@app.get("/billing/pending-payment")
def current_pending_premium_payment(authorization: str = Header(default="")):
    connection = _premium_connection()
    try:
        user = _require_premium_user(connection, authorization)
        return {"payment": premium.pending_payment_for_user(connection, user["user_id"])}
    finally:
        connection.close()


@app.post("/billing/payments/{payment_id}/verify")
def verify_premium_payment(payment_id: str, authorization: str = Header(default="")):
    connection = _premium_connection()
    try:
        user = _require_premium_user(connection, authorization)
        result = premium.verify_pending_payment(connection, payment_id, user["user_id"])
        if result is None:
            raise HTTPException(status_code=404, detail="Payment not found.")
        return result
    finally:
        connection.close()


@app.get("/premium/me")
def premium_entitlement(authorization: str = Header(default="")):
    connection = _premium_connection()
    try:
        user = _require_premium_user(connection, authorization)
        subscription = premium.active_subscription(connection, user["user_id"])
        creator = _is_creator_account(user)
        return {
            "creator": creator,
            "premium_active": creator or subscription is not None,
            "subscription": ({"plan_id": "creator", "status": "active", "billing": "complimentary"} if creator else subscription),
            "renewal_available": False if creator else premium.renewal_window_open(connection, user["user_id"]),
        }
    finally:
        connection.close()


@app.get("/premium/telegram/status")
def premium_telegram_status(authorization: str = Header(default="")):
    connection = _premium_connection()
    try:
        user = _require_premium_user(connection, authorization)
        _require_active_premium(connection, user)
        return premium_telegram.link_status(connection, user["user_id"])
    finally:
        connection.close()


@app.post("/premium/telegram/link")
def create_premium_telegram_link(authorization: str = Header(default="")):
    connection = _premium_connection()
    try:
        user = _require_premium_user(connection, authorization)
        _require_active_premium(connection, user)
        token = premium_telegram.create_link_token(connection, user["user_id"])
        username = os.getenv("TELEGRAM_BOT_USERNAME", "").strip().lstrip("@")
        if not username:
            raise HTTPException(status_code=503, detail="Telegram bot username is not configured.")
        return {
            "status": "link_pending",
            "bot_url": "https://t.me/" + username + "?start=" + token["token"],
            "expires_at": token["expires_at"],
            "instructions": "Open the bot link and press Start. This explicitly opts you in to Premium delivery. Send /stop at any time to opt out.",
        }
    finally:
        connection.close()


@app.delete("/premium/telegram/link")
def remove_premium_telegram_link(authorization: str = Header(default="")):
    connection = _premium_connection()
    try:
        user = _require_premium_user(connection, authorization)
        premium_telegram.unlink_chat(connection, user["user_id"])
        return {"status": "unlinked"}
    finally:
        connection.close()


@app.post("/integrations/telegram/webhook")
def receive_telegram_webhook(
    update: dict,
    secret_token: str = Header(default="", alias="X-Telegram-Bot-Api-Secret-Token"),
):
    expected = premium_telegram.telegram_webhook_secret()
    if not expected or not hmac.compare_digest(expected, secret_token):
        raise HTTPException(status_code=403, detail="Invalid Telegram webhook secret.")
    connection = _premium_connection()
    try:
        result = premium_telegram.process_telegram_update(connection, update)
        message = update.get("message") if isinstance(update, dict) else None
        chat_id = (message.get("chat") or {}).get("id") if isinstance(message, dict) else None
        if chat_id is not None and result["status"] == "linked":
            premium_telegram._telegram_send(
                chat_id,
                "Sports Machine: Telegram delivery is now linked to your Premium account. Send /stop to opt out.",
            )
        elif chat_id is not None and result["status"] == "opted_out":
            premium_telegram._telegram_send(chat_id, "Sports Machine: Telegram delivery has been stopped.")
        elif chat_id is not None and result["status"] == "ignored":
            command_text = message.get("text", "").strip().split()
            command = command_text[0].split("@", 1)[0] if command_text else ""
            if command in {"/start", "/help"}:
                premium_telegram._telegram_send(
                    chat_id,
                    "Welcome to Sports Machine Premium! To connect Telegram, sign in to your Sports Machine account, open the Telegram connection option in your account, and create a one-time linking link. Open that link and press Start here. An active Premium subscription is required. Send /stop at any time to opt out.",
                )
        return {"ok": True, "status": result["status"]}
    finally:
        connection.close()


@app.post("/internal/telegram/deliver")
def deliver_premium_telegram_message(
    request: dict,
    authorization: str = Header(default=""),
):
    scheme, _, supplied = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not premium_telegram.verify_delivery_token(supplied):
        raise HTTPException(status_code=401, detail="Invalid delivery credentials.")
    connection = _premium_connection()
    try:
        try:
            return premium_telegram.deliver_to_active_subscribers(
                connection,
                request.get("message"),
                request.get("delivery_key"),
            )
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error))
        except RuntimeError as error:
            raise HTTPException(status_code=503, detail=str(error))
    finally:
        connection.close()


@app.post("/internal/telegram/publish-latest")
def publish_latest_premium_telegram_update(
    authorization: str = Header(default=""),
):
    scheme, _, supplied = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not premium_telegram.verify_delivery_token(supplied):
        raise HTTPException(status_code=401, detail="Invalid delivery credentials.")
    # This helper is also a FastAPI route; when called directly from this
    # internal publisher, FastAPI does not inject Header defaults. Pass the
    # configured ingest bearer token explicitly instead of a Header object.
    ingest_token = os.getenv("SPORTS_MACHINE_INGEST_TOKEN", "")
    result = build_automatic_multi_sport_slip_proposals(
        preview=False, authorization=f"Bearer {ingest_token}" if ingest_token else ""
    )
    if not result.get("slips"):
        return {
            "status": "no_qualifying_slips",
            "generated_at": result.get("generated_at"),
            "snapshot_id": result.get("archive", {}).get("snapshot_id"),
            "delivery": {"eligible": 0, "sent": 0, "failed": 0, "duplicate": 0},
        }
    message = premium_telegram.build_premium_slip_message(result)
    delivery_key = "premium-daily-proposals:" + str(result.get("date_utc", "unknown-date"))
    connection = _premium_connection()
    try:
        delivery = premium_telegram.deliver_to_active_subscribers(
            connection, message, delivery_key,
        )
    finally:
        connection.close()
    return {
        "status": "published",
        "generated_at": result.get("generated_at"),
        "snapshot_id": result.get("archive", {}).get("snapshot_id"),
        "delivery_key": delivery_key,
        "delivery": delivery,
    }


@app.get("/premium/slips/automatic")
def premium_automatic_slips(
    max_quote_age_minutes: int = 15,
    horizon_hours: int = 72,
    min_bookmakers: int = 3,
    min_combined_odds: float = 2.50,
    max_combined_odds: float = 20.00,
    sports: str = None,
    authorization: str = Header(default=""),
):
    connection = _premium_connection()
    try:
        user = _require_premium_user(connection, authorization)
        _require_active_premium(connection, user)
    finally:
        connection.close()
    return build_automatic_multi_sport_slip_proposals(
        max_quote_age_minutes=max_quote_age_minutes,
        horizon_hours=horizon_hours,
        min_bookmakers=min_bookmakers,
        min_combined_odds=min_combined_odds,
        max_combined_odds=max_combined_odds,
        sports=sports,
        preview=False,
    )


@app.get("/premium/slips/history")
def premium_slip_history(limit: int = 20, authorization: str = Header(default="")):
    connection = _premium_connection()
    try:
        user = _require_premium_user(connection, authorization)
        _require_active_premium(connection, user)
        try:
            snapshots = list_slip_snapshots(connection, limit=limit)
            return {"count": len(snapshots), "snapshots": snapshots}
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error))
    finally:
        connection.close()


@app.get("/premium/slips/history/{snapshot_id}")
def premium_slip_snapshot(snapshot_id: str, authorization: str = Header(default="")):
    connection = _premium_connection()
    try:
        user = _require_premium_user(connection, authorization)
        _require_active_premium(connection, user)
        snapshot = get_slip_snapshot(connection, snapshot_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail="Slip snapshot not found.")
        return snapshot
    finally:
        connection.close()


@app.get("/account", include_in_schema=False)
def premium_account_page_route():
    """Serve the same-origin account, sign-in and Premium checkout page."""
    return premium_account_page()


@app.get("/dashboard", include_in_schema=False)
def football_dashboard_page():
    """Serve the same-origin live football proposal dashboard."""
    return football_dashboard()


@app.post("/slips/markets/candidates")
def generate_market_candidates(request: dict):
    """Build explainable candidates; unvalidated market models remain excluded."""
    try:
        event = request.get("event")
        candidates = build_market_candidates(
            event,
            request.get("quotes"),
            max_age_seconds=request.get("max_age_seconds", 300),
        )
        return {
            "status": "analyzed",
            "event_id": event["event_id"],
            "candidate_count": len(candidates),
            "eligible_count": sum(
                item["eligibility_status"] == "eligible" for item in candidates
            ),
            "candidates": candidates,
        }
    except (KeyError, TypeError, ValueError) as error:
        raise HTTPException(status_code=422, detail=str(error))


@app.post("/slips/markets/dependencies")
def analyze_slip_market_dependencies(request: dict):
    """Detect same-event exposure and obvious logical conflicts."""
    try:
        return analyze_market_dependencies(request.get("selections"))
    except (TypeError, ValueError) as error:
        raise HTTPException(status_code=422, detail=str(error))


@app.post("/slips/generate")
def generate_slips(request: dict):
    """Generate unapproved proposals; same-event multi-market is fail-closed."""
    try:
        return generate_slip_proposals(
            request.get("candidates"),
            request.get("objective", {}),
        )
    except (TypeError, ValueError) as error:
        raise HTTPException(status_code=422, detail=str(error))


@app.post("/slips/markets/optimize")
def optimize_market_slips(request: dict):
    """Keep optimizer private until candidate provenance and auth are server-owned."""
    raise HTTPException(
        status_code=503,
        detail=(
            "The optimizer engine is implemented internally, but public proposal "
            "generation is disabled until trusted candidate storage and API "
            "authentication are connected."
        ),
    )


@app.post("/sports/contracts/market-quote/validate")
def validate_sports_market_quote(quote: dict):
    try:
        return validate_market_quote(quote)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
