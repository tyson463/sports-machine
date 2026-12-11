"""Ingest free public SportyBet Kenya football 1X2 fixtures and prices.
Only exact registered tournament/category mappings are accepted. This feed is
one bookmaker, so generated proposals are labelled single-book implied estimates.
"""
from datetime import datetime, timedelta, timezone
import math
import re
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
    label, outcome_id = _norm(outcome.get("desc") or outcome.get("name")), str(outcome.get("id") or "")
    if label in {"home", "home win", "1", _norm(home)} or outcome_id == "1": return home
    if label in {"draw", "tie", "x"} or outcome_id == "2": return "Draw"
    if label in {"away", "away win", "2", _norm(away)} or outcome_id == "3": return away
    return None

def _market_kind(market):
    """Identify only supported full-time markets; never collapse specials into main markets."""
    desc = _norm(market.get("desc") or market.get("name"))
    market_id = str(market.get("id") or "")
    if " and " in desc or any(token in desc for token in (
        "first half", "1st half", "half time", "second half", "2nd half",
        "1up", "2up", "interval", "correct score", "exact",
    )):
        return None
    if market_id == "1" or desc in {
        "1x2", "1x2 | full time", "1x2 full time",
        "match result", "full time result",
    }:
        return "1x2"
    if "both teams to score" in desc or "btts" in desc or "gg/ng" in desc or market_id == "29":
        return "both_teams_to_score"
    if "double chance" in desc or market_id == "10":
        return "double_chance"
    if "draw no bet" in desc or desc == "dnb":
        return "draw_no_bet"
    if market_id == "18":
        return "totals"
    # BetPawa's full-time match-goals market. Exclude team, corner and card totals.
    if desc in {
        "over/under", "over/under | full time", "over/under full time",
        "total goals", "total goals over/under | full time",
        "total goals over under full time", "goals total", "match goals",
    }:
        return "totals"
    if desc.startswith("total goals over/under") and not any(
        token in desc for token in ("home", "away", "team", "first half", "second half")
    ):
        return "totals"
    return None

def _line_point(outcome, market):
    """Read a total-goals line from structured fields or an explicit label."""
    for source in (outcome, market):
        for key in ("point", "handicap", "specifier", "line", "value"):
            raw = source.get(key)
            if raw is None:
                continue
            try:
                return float(raw)
            except (TypeError, ValueError):
                match = re.search(r"(?:total|goals?)\s*[=:]?\s*(\d+(?:\.\d+)?)", str(raw), re.I)
                if match:
                    return float(match.group(1))
    label = str(outcome.get("desc") or outcome.get("name") or "")
    match = re.search(r"(?:over|under)\s*(\d+(?:\.\d+)?)", label, re.I)
    if match:
        return float(match.group(1))
    return None


def _normalize_market_outcome(kind, outcome, market, home, away):
    label = _norm(outcome.get("desc") or outcome.get("name"))
    if kind == "1x2":
        return _outcome_selection(outcome, home, away), None
    if kind == "totals":
        if label.startswith("over") or label in {"o", "over"}:
            selection = "Over"
        elif label.startswith("under") or label in {"u", "under"}:
            selection = "Under"
        else:
            return None, None
        point = _line_point(outcome, market)
        return (selection, point) if point is not None else (None, None)
    if kind == "both_teams_to_score":
        if label in {"yes", "y", "gg", "both teams to score yes"}:
            return "Yes", None
        if label in {"no", "n", "ng", "both teams to score no"}:
            return "No", None
        return None, None
    if kind == "double_chance":
        aliases = {
            "1x": "1X", "1 x": "1X", "1/x": "1X", "home/draw": "1X", "home or draw": "1X",
            "12": "12", "1 2": "12", "1/2": "12", "home/away": "12", "home or away": "12",
            "x2": "X2", "x 2": "X2", "x/2": "X2", "draw/away": "X2", "draw or away": "X2",
        }
        return aliases.get(label), None
    if kind == "draw_no_bet":
        if label in {"home", "home win", _norm(home)}:
            return home, None
        if label in {"away", "away win", _norm(away)}:
            return away, None
    return None, None


def normalize_payload(payload, *, now=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(timezone.utc)
    events, quotes, unmapped, seen = [], [], 0, set()
    for tournament in (payload.get("data") or {}).get("tournaments") or []:
        if not isinstance(tournament, dict):
            continue
        competition_id = _competition_id(tournament.get("name"), tournament.get("categoryName"))
        if not competition_id:
            unmapped += len(tournament.get("events") or [])
            continue
        for item in tournament.get("events") or []:
            if not isinstance(item, dict):
                continue
            event_id = str(item.get("eventId") or "").strip()
            home, away = item.get("homeTeamName"), item.get("awayTeamName")
            if not event_id or not isinstance(home, str) or not isinstance(away, str):
                continue
            try:
                kickoff = datetime.fromtimestamp(int(item["estimateStartTime"]) / 1000, tz=timezone.utc)
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if not now < kickoff <= now + timedelta(hours=MAX_HORIZON_HOURS):
                continue
            internal_id = canonical_event_id("football", competition_id, home.strip(), away.strip(), kickoff.isoformat())
            if internal_id not in seen:
                seen.add(internal_id)
                events.append({
                    "event_id": internal_id, "competition_id": competition_id, "sport": "football",
                    "start_time": kickoff.isoformat(), "participant_a": home.strip(), "participant_b": away.strip(),
                    "status": "scheduled", "provider": PROVIDER, "source_observed_at": now.isoformat(),
                    "provider_tournament_name": str(tournament.get("name") or ""),
                    "provider_category_name": str(tournament.get("categoryName") or ""),
                })
            # Normalize every explicitly recognized market, not just market id=1.
            for market in item.get("markets") or []:
                if not isinstance(market, dict) or not _market_open(market):
                    continue
                kind = _market_kind(market)
                if not kind:
                    continue
                for outcome in market.get("outcomes") or []:
                    if not isinstance(outcome, dict) or outcome.get("isActive") is False:
                        continue
                    selection, point = _normalize_market_outcome(
                        kind, outcome, market, home.strip(), away.strip()
                    )
                    try:
                        odds = float(outcome.get("odds"))
                    except (TypeError, ValueError):
                        continue
                    if not selection or not math.isfinite(odds) or odds <= 1:
                        continue
                    quotes.append({
                        "event_id": internal_id, "competition_id": competition_id, "sport": "football",
                        "market": kind, "selection": selection, "odds": odds, "provider": PROVIDER,
                        "bookmaker": BOOKMAKER, "point": point, "captured_at": now.isoformat(),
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
            "markets": sorted({quote["market"] for quote in quotes}),
            "probability_note": "Single-bookmaker no-vig implied probability; not multi-bookmaker consensus or a validated prediction."}


if __name__ == "__main__":
    import json
    import os
    import sys

    report = sync()
    report_path = os.getenv("SPORTYBET_SYNC_REPORT", "sportybet_sync_report.json")
    with open(report_path, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
    print(json.dumps({
        key: value for key, value in report.items()
        if key not in {"error"}
    }, sort_keys=True))
    if report.get("status") == "provider_error":
        print(report.get("error", "SportyBet sync failed"), file=sys.stderr)
        raise SystemExit(1)
