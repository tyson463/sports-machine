"""Ingest free public SportyBet Kenya football 1X2 fixtures and prices.
Only exact registered tournament/category mappings are accepted. This feed is
one bookmaker, so generated proposals are labelled single-book implied estimates.
"""
from datetime import datetime, timedelta, timezone
from event_identity import canonical_event_id
from sport_market_registry import COMPETITIONS
from sports_market_store import connect, record_event, record_market_quote
from sportybet_direct_booking import _fixtures

PROVIDER = "sportybet"
BOOKMAKER = "SportyBet Kenya"
MAX_HORIZON_HOURS = 72
ALIASES = {
    "eng_premier_league": {"premier league", "english premier league"},
    "eng_championship": {"championship", "efl championship"},
    "esp_la_liga": {"la liga", "laliga"},
    "ita_serie_a": {"serie a", "italian serie a"},
    "ger_bundesliga": {"bundesliga", "1 bundesliga"},
    "fra_ligue_1": {"ligue 1"}, "ned_eredivisie": {"eredivisie"},
    "por_primeira_liga": {"primeira liga", "liga portugal"},
    "sco_premiership": {"scottish premiership", "premiership"},
    "uefa_champions_league": {"champions league", "uefa champions league"},
    "uefa_europa_league": {"europa league", "uefa europa league"},
    "sau_pro_league": {"saudi pro league", "roshn saudi league"},
    "tur_super_lig": {"super lig", "süper lig"},
}

def _norm(value):
    return " ".join(str(value or "").casefold().replace("-", " ").split())

def _competition_id(tournament_name, category_name):
    tournament, category = _norm(tournament_name), _norm(category_name)
    matches = []
    for competition_id, item in COMPETITIONS.items():
        if item["sport"] != "football":
            continue
        aliases = ALIASES.get(competition_id, set()) | {_norm(item["name"])}
        if tournament not in aliases:
            continue
        region = _norm(item["region"])
        region_ok = category in {"europe", "international", "international clubs"} if region == "europe" else category == region
        if region_ok:
            matches.append(competition_id)
    return matches[0] if len(matches) == 1 else None

def _market_open(market):
    return str(market.get("status", "0")).casefold() in {"0", "active", "open"}

def _outcome_selection(outcome, home, away):
    label, outcome_id = _norm(outcome.get("desc")), str(outcome.get("id") or "")
    if label in {"home", "home win", _norm(home)} or outcome_id == "1": return home
    if label in {"draw", "tie"} or outcome_id == "2": return "Draw"
    if label in {"away", "away win", _norm(away)} or outcome_id == "3": return away
    return None

def normalize_payload(payload, *, now=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(timezone.utc)
    events, quotes, unmapped, seen = [], [], 0, set()
    for tournament in (payload.get("data") or {}).get("tournaments") or []:
        if not isinstance(tournament, dict): continue
        competition_id = _competition_id(tournament.get("name"), tournament.get("categoryName"))
        if not competition_id:
            unmapped += len(tournament.get("events") or [])
            continue
        for item in tournament.get("events") or []:
            if not isinstance(item, dict): continue
            event_id = str(item.get("eventId") or "").strip()
            home, away = item.get("homeTeamName"), item.get("awayTeamName")
            if not event_id or not isinstance(home, str) or not isinstance(away, str): continue
            try: kickoff = datetime.fromtimestamp(int(item["estimateStartTime"]) / 1000, tz=timezone.utc)
            except (KeyError, TypeError, ValueError, OverflowError): continue
            if not now < kickoff <= now + timedelta(hours=MAX_HORIZON_HOURS): continue
            internal_id = canonical_event_id("football", competition_id, home.strip(), away.strip(), kickoff.isoformat())
            if internal_id in seen: continue
            seen.add(internal_id)
            events.append({
                "event_id": internal_id, "competition_id": competition_id, "sport": "football",
                "start_time": kickoff.isoformat(), "participant_a": home.strip(), "participant_b": away.strip(),
                "status": "scheduled", "provider": PROVIDER, "source_observed_at": now.isoformat(),
                "provider_tournament_name": str(tournament.get("name") or ""),
                "provider_category_name": str(tournament.get("categoryName") or ""),
            })
            markets = [m for m in (item.get("markets") or []) if isinstance(m, dict)
                       and (str(m.get("id")) == "1" or _norm(m.get("desc")) in {"1x2", "match result", "full time result"})
                       and _market_open(m)]
            if len(markets) != 1: continue
            for outcome in markets[0].get("outcomes") or []:
                if not isinstance(outcome, dict) or outcome.get("isActive") is False: continue
                selection = _outcome_selection(outcome, home.strip(), away.strip())
                try: odds = float(outcome.get("odds"))
                except (TypeError, ValueError): continue
                if not selection or odds <= 1: continue
                quotes.append({
                    "event_id": internal_id, "competition_id": competition_id, "sport": "football",
                    "market": "1x2", "selection": selection, "odds": odds, "provider": PROVIDER,
                    "bookmaker": BOOKMAKER, "captured_at": now.isoformat(),
                })
    return {"events": events, "quotes": quotes, "unmapped_events": unmapped}

def sync(*, now=None):
    now = now or datetime.now(timezone.utc)
    try: normalized = normalize_payload(_fixtures(), now=now)
    except Exception as error:
        return {"provider": PROVIDER, "status": "provider_error",
                "error": f"{type(error).__name__}: {str(error)[:250]}",
                "events_inserted": 0, "quotes_inserted": 0}
    events, quotes = normalized["events"], normalized["quotes"]
    if not events or not quotes:
        return {"provider": PROVIDER, "status": "no_eligible_quotes",
                "events_received": len(events), "quotes_received": len(quotes),
                "unmapped_events": normalized["unmapped_events"],
                "events_inserted": 0, "quotes_inserted": 0}
    connection = connect()
    try:
        event_results = [record_event(connection, event, commit=False) for event in events]
        quote_results = [record_market_quote(connection, quote, commit=False) for quote in quotes]
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally: connection.close()
    return {"provider": PROVIDER, "status": "ingested", "events_received": len(events),
            "events_inserted": sum(row["inserted"] for row in event_results),
            "quotes_received": len(quotes), "quotes_inserted": sum(row["inserted"] for row in quote_results),
            "unmapped_events": normalized["unmapped_events"], "bookmaker": BOOKMAKER,
            "markets": ["1x2"],
            "probability_note": "Single-bookmaker no-vig implied probability; not multi-bookmaker consensus or a validated prediction."}
