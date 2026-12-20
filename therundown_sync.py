"""Quota-bounded TheRundown v2 multi-sport odds ingestion.

One sport snapshot per run. A zero-datapoint market-count preflight estimates
usage before the billed snapshot. The free-plan budgets are deliberately capped
below the published hard limits. Only source-updated, open main-line prices are
accepted; capture time reflects the delayed snapshot's data-availability time.
"""
from datetime import datetime, timedelta, timezone
import calendar
import json
import math
import os
from pathlib import Path
import time

import httpx

from sports_data_contracts import validate_event_payload, validate_market_quote
from sports_market_store import connect, record_event, record_market_quote
from event_identity import canonical_event_id


PROVIDER = "therundown"
BASE_URL = "https://therundown.io/api/v2"
BASE_URL_V1 = "https://therundown.io/api/v1"
AFFILIATES = {
    "19": "DraftKings",
    "22": "BetMGM",
    "23": "FanDuel",
}

# Only competitions registered in sport_market_registry are enabled.
# IDs are from TheRundown's public /api/v2/sports catalogue.
# Core delivery sports are rotated first so a single-snapshot free-tier run
# reaches basketball, tennis, ice hockey and football before secondary sports.
# Keep all registered competitions; quota preflight still decides whether a
# billed snapshot is affordable.
SPORT_ROTATION = (
    (4, "basketball", "nba", "NBA"),
    (6, "ice_hockey", "nhl", "NHL"),
    (39, "tennis", "wta_tour", "WTA Tour"),
    (13, "football", "ger_bundesliga", "Bundesliga"),
    (38, "tennis", "atp_tour", "ATP Tour"),
    (11, "football", "eng_premier_league", "Premier League"),
    (12, "football", "fra_ligue_1", "Ligue 1"),
    (14, "football", "esp_la_liga", "La Liga"),
    (15, "football", "ita_serie_a", "Serie A"),
    (16, "football", "uefa_champions_league", "UEFA Champions League"),
    (17, "football", "uefa_europa_league", "UEFA Europa League"),
    (10, "football", "usa_mls", "Major League Soccer"),
    (18, "football", "fifa_world_cup", "FIFA World Cup"),
    (19, "football", "jpn_j1", "J1 League"),
    (34, "football", "mex_liga_mx", "Liga MX"),
    (44, "football", "esp_copa_del_rey", "Copa del Rey"),
    (8, "basketball", "wnba", "WNBA"),
    (5, "basketball", "ncaa_mens", "NCAA Men's Basketball"),
    (2, "american_football", "nfl", "NFL"),
    (1, "american_football", "ncaaf", "NCAA Football"),
    (9, "american_football", "cfl", "Canadian Football League"),
    (3, "baseball", "mlb", "Major League Baseball"),
    (20, "cricket", "cricket_ipl", "Indian Premier League"),
    (21, "cricket", "cricket_international_t20", "International T20"),
    (7, "mma", "mma_mixed_martial_arts", "UFC/MMA"),
)

CORE_ROTATION_COUNT = 5

# TheRundown V2 market IDs: 1=winner/moneyline, 2=handicap/spread,
# 3=total. Internal names must match sport_market_registry exactly.
MARKET_BY_SPORT = {
    "football": {"1": "1x2", "2": "asian_handicap", "3": "totals"},
    "basketball": {"1": "moneyline", "2": "spread", "3": "game_totals"},
    "tennis": {"1": "match_winner", "2": "game_handicap", "3": "total_games"},
    "baseball": {"1": "moneyline", "2": "run_line", "3": "game_totals"},
    "ice_hockey": {"1": "moneyline", "2": "puck_line", "3": "game_totals"},
    "american_football": {"1": "moneyline", "2": "point_spread", "3": "game_totals"},
    "cricket": {"1": "match_winner", "3": "match_totals"},
    "mma": {"1": "fight_winner"},
}

MAX_PARTICIPANTS = {
    "football": {"1": 3, "2": 2, "3": 2},
    "basketball": {"1": 2, "2": 2, "3": 2},
    "tennis": {"1": 2, "2": 2, "3": 2},
    "baseball": {"1": 2, "2": 2, "3": 2},
    "ice_hockey": {"1": 2, "2": 2, "3": 2},
    "american_football": {"1": 2, "2": 2, "3": 2},
    "cricket": {"1": 2, "3": 2},
    "mma": {"1": 2},
}

TEAM_SPORTS = {"football", "basketball", "baseball", "ice_hockey", "american_football"}
FREE_DAILY_BUDGET = 20_000
FREE_MONTHLY_BUDGET = 200_000


def american_to_decimal(value):
    number = float(value)
    if not math.isfinite(number) or number == 0:
        raise ValueError("American price must be a finite non-zero number")
    result = 1.0 + number / 100.0 if number > 0 else 1.0 + 100.0 / abs(number)
    if not math.isfinite(result) or result <= 1:
        raise ValueError("Converted decimal odds are invalid")
    return result


def _aware_time(value):
    if not value:
        return None
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _event_start(event):
    candidates = [event.get("event_date"), event.get("start_time"), event.get("start_at")]
    schedule = event.get("schedule")
    if isinstance(schedule, dict):
        candidates.extend([schedule.get("start_time"), schedule.get("event_date"), schedule.get("date")])
    for value in candidates:
        try:
            parsed = _aware_time(value)
        except (TypeError, ValueError):
            parsed = None
        if parsed is not None:
            return parsed
    return None


def _team_name(row):
    name = str(row.get("name") or "").strip()
    mascot = str(row.get("mascot") or "").strip()
    if mascot and mascot.casefold() not in name.casefold():
        name = (name + " " + mascot).strip()
    return name


def _participants(event, sport):
    teams = event.get("teams")
    if not isinstance(teams, list) or len(teams) < 2:
        return None, None
    home = next((row for row in teams if isinstance(row, dict) and row.get("is_home") is True), None)
    away = next((row for row in teams if isinstance(row, dict) and row.get("is_away") is True), None)
    score = event.get("score") if isinstance(event.get("score"), dict) else {}
    if home is None or away is None:
        home_id = score.get("team_id_home")
        away_id = score.get("team_id_away")
        if home_id is not None and away_id is not None:
            home = next((row for row in teams if str(row.get("team_id")) == str(home_id)), None)
            away = next((row for row in teams if str(row.get("team_id")) == str(away_id)), None)
    if home is not None and away is not None:
        first, second = home, away
    else:
        valid = [row for row in teams if isinstance(row, dict)]
        if len(valid) < 2:
            return None, None
        # TheRundown's team order is away @ home for team sports.
        first, second = (valid[1], valid[0]) if sport in TEAM_SPORTS else (valid[0], valid[1])
    a, b = _team_name(first), _team_name(second)
    if not a or not b or a.casefold() == b.casefold():
        return None, None
    return a, b


def _event_status(event, kickoff, now):
    score = event.get("score")
    status = str(score.get("event_status") or "").upper() if isinstance(score, dict) else ""
    if any(token in status for token in ("FINAL", "IN_PROGRESS", "HALFTIME", "POSTPONED", "CANCELLED")):
        return None
    return "scheduled" if kickoff > now else None


def normalize_snapshot(payload, *, sport_id, sport, competition_id,
                       competition_name, fetched_at, now=None, market_ids=None):
    now = now or datetime.now(timezone.utc)
    events, quotes = [], []
    rejected_quotes = 0
    rows = payload.get("events", []) if isinstance(payload, dict) else []
    if not isinstance(rows, list):
        raise ValueError("TheRundown events response is malformed")
    market_map = MARKET_BY_SPORT[sport]
    allowed_market_ids = None if market_ids is None else {str(value) for value in market_ids}

    for item in rows:
        if not isinstance(item, dict) or not item.get("event_id"):
            continue
        kickoff = _event_start(item)
        participant_a, participant_b = _participants(item, sport)
        if kickoff is None or not participant_a or not participant_b:
            continue
        status = _event_status(item, kickoff, now)
        if status is None:
            continue
        event_id = canonical_event_id(
            sport, competition_id, participant_a, participant_b, kickoff.isoformat(),
        )
        try:
            normalized_event = validate_event_payload({
                "event_id": event_id,
                "competition_id": competition_id,
                "sport": sport,
                "start_time": kickoff.isoformat(),
                "participant_a": participant_a,
                "participant_b": participant_b,
                "status": status,
                "provider": PROVIDER,
                "source_observed_at": fetched_at.isoformat(),
                "provider_tournament_name": competition_name,
            })
        except (TypeError, ValueError):
            continue
        events.append(normalized_event)

        for market in item.get("markets") or []:
            if not isinstance(market, dict):
                continue
            period_id = market.get("period_id")
            if period_id not in (None, 0, "0"):
                continue
            market_id = str(market.get("market_id"))
            if allowed_market_ids is not None and market_id not in allowed_market_ids:
                continue
            internal_market = market_map.get(market_id)
            if internal_market is None:
                continue
            for participant in market.get("participants") or []:
                if not isinstance(participant, dict):
                    continue
                selection = str(participant.get("name") or "").strip()
                if not selection:
                    continue
                for line in participant.get("lines") or []:
                    if not isinstance(line, dict):
                        continue
                    raw_point = line.get("value")
                    try:
                        point = float(raw_point) if raw_point not in (None, "") else None
                    except (TypeError, ValueError):
                        rejected_quotes += 1
                        continue
                    if market_id != "1" and point is None:
                        rejected_quotes += 1
                        continue
                    prices = line.get("prices") or {}
                    if not isinstance(prices, dict):
                        continue
                    for affiliate_id, price_row in prices.items():
                        bookmaker = AFFILIATES.get(str(affiliate_id))
                        if bookmaker is None or not isinstance(price_row, dict):
                            continue
                        if price_row.get("closed_at") or price_row.get("is_closed") is True:
                            continue
                        source_updated_at = _aware_time(price_row.get("updated_at"))
                        if source_updated_at is None or source_updated_at > now + timedelta(minutes=5):
                            rejected_quotes += 1
                            continue
                        # TheRundown REST returns the current snapshot at its
                        # plan delay. updated_at is the last price change, not
                        # the time we observed this unchanged current price.
                        captured_at = fetched_at
                        try:
                            decimal_odds = american_to_decimal(price_row.get("price"))
                            quote = validate_market_quote({
                                "event_id": event_id,
                                "competition_id": competition_id,
                                "sport": sport,
                                "market": internal_market,
                                "selection": selection,
                                "odds": decimal_odds,
                                "provider": PROVIDER,
                                "bookmaker": bookmaker,
                                "point": point,
                                "captured_at": captured_at.isoformat(),
                            })
                        except (TypeError, ValueError):
                            rejected_quotes += 1
                            continue
                        quotes.append(quote)
    return {
        "events": events,
        "quotes": quotes,
        "events_seen": len(rows),
        "rejected_quotes": rejected_quotes,
        "bookmakers_received": sorted({row.get("bookmaker") for row in quotes if row.get("bookmaker")}),
    }


def _winner_market_coverage(event, sport, now=None):
    """Score complete affiliate coverage for the main winner market in one event snapshot."""
    expected_participants = MAX_PARTICIPANTS.get(sport, {}).get("1", 2)
    for market in event.get("markets") or []:
        if not isinstance(market, dict) or str(market.get("market_id")) != "1":
            continue
        if market.get("period_id") not in (None, 0, "0"):
            continue
        participants = [
            item for item in (market.get("participants") or [])
            if isinstance(item, dict) and str(item.get("name") or "").strip()
        ]
        if len(participants) < expected_participants:
            continue
        affiliate_sets = []
        for participant in participants[:expected_participants]:
            available = set()
            for line in participant.get("lines") or []:
                if not isinstance(line, dict):
                    continue
                prices = line.get("prices") or {}
                if not isinstance(prices, dict):
                    continue
                for affiliate_id, price_row in prices.items():
                    if str(affiliate_id) not in AFFILIATES or not isinstance(price_row, dict):
                        continue
                    if price_row.get("closed_at") or price_row.get("is_closed") is True:
                        continue
                    updated = _aware_time(price_row.get("updated_at"))
                    if updated is None or (now is not None and updated > now + timedelta(minutes=5)):
                        continue
                    try:
                        american_to_decimal(price_row.get("price"))
                    except (TypeError, ValueError):
                        continue
                    available.add(str(affiliate_id))
            affiliate_sets.append(available)
        if len(affiliate_sets) == expected_participants:
            complete = set.intersection(*affiliate_sets) if affiliate_sets else set()
            return len(complete), sum(len(values) for values in affiliate_sets)
    return 0, 0


def selected_sport(run_number=None, sport_id=None, rotation_index=None):
    if sport_id is not None:
        requested = int(sport_id)
        match = next((row for row in SPORT_ROTATION if row[0] == requested), None)
        if match is None:
            raise ValueError("Unsupported TheRundown sport id")
        return match, SPORT_ROTATION.index(match)
    if rotation_index is not None:
        index = max(0, int(rotation_index)) % len(SPORT_ROTATION)
        return SPORT_ROTATION[index], index
    try:
        number = int(run_number if run_number is not None else os.getenv("GITHUB_RUN_NUMBER", "0"))
    except (TypeError, ValueError):
        number = 0
    index = max(0, number) % len(SPORT_ROTATION)
    return SPORT_ROTATION[index], index


def _load_usage(path, now):
    day = now.date().isoformat()
    month = now.strftime("%Y-%m")
    try:
        data = json.loads(Path(path).read_text())
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    if data.get("day") != day:
        data = {
            "day": day,
            "daily_datapoints": 0,
            "monthly_datapoints": data.get("monthly_datapoints", 0),
            "month": month,
            "secondary_rotation_index": data.get("secondary_rotation_index", 0),
        }
    if data.get("month") != month:
        data["month"] = month
        data["monthly_datapoints"] = 0
    data.setdefault("daily_datapoints", 0)
    data.setdefault("monthly_datapoints", 0)
    data.setdefault("requests", 0)
    data.setdefault("secondary_rotation_index", 0)
    return data


def _write_usage(path, usage):
    Path(path).write_text(json.dumps(usage, indent=2, sort_keys=True))




# Season variants can carry the live NBA/NHL schedule outside the base league ID.
SPORT_DATE_VARIANTS = {
    4: (4, 23, 24, 32),  # NBA regular season, preseason, playoffs, Summer League
    6: (6, 27, 28),      # NHL regular season, preseason, playoffs
    39: (39,),            # WTA Tour
    38: (38,),            # ATP Tour
    13: (13,), 11: (11,), 12: (12,), 14: (14,), 15: (15,),
    16: (16,), 17: (17,), 10: (10,), 18: (18,), 19: (19,),
    34: (34,), 44: (44,),  # configured football competitions
}


def _upcoming_sport_date(http, sport_id, *, api_key, now, usage, usage_path, report, sleep_fn):
    variants = SPORT_DATE_VARIANTS.get(sport_id)
    if not variants:
        return sport_id, now.astimezone(timezone.utc).date().isoformat()
    sleep_fn(1.1)
    response = http.get(
        f"{BASE_URL}/sports/dates",
        params={
            "sport_ids": ",".join(str(value) for value in variants),
            "format": "epoch",
            "exclude_canceled": "true",
        },
        headers={"X-TheRundown-Key": api_key},
    )
    report["requests_made"] += 1
    usage["requests"] = int(usage.get("requests", 0)) + 1
    usage["last_sport_dates_at"] = datetime.now(timezone.utc).isoformat()
    _write_usage(usage_path, usage)
    response.raise_for_status()
    payload = response.json()
    candidates = []
    for variant in variants:
        body = payload.get(str(variant), {}) if isinstance(payload, dict) else {}
        dates = body.get("dates", []) if isinstance(body, dict) else []
        for raw_stamp in dates if isinstance(dates, list) else []:
            try:
                stamp = float(raw_stamp)
                kickoff = datetime.fromtimestamp(stamp, timezone.utc)
            except (TypeError, ValueError, OverflowError, OSError):
                continue
            if kickoff > now:
                candidates.append((kickoff, variant))
    if not candidates:
        return sport_id, now.astimezone(timezone.utc).date().isoformat()
    kickoff, selected_variant = min(candidates, key=lambda item: item[0])
    return selected_variant, kickoff.date().isoformat()


def _upcoming_event_ids(payload, *, now, limit):
    """Return the nearest scheduled canonical event IDs from the non-billable V1 schedule."""
    rows = payload.get("schedules", []) if isinstance(payload, dict) else []
    if not isinstance(rows, list):
        rows = payload.get("events", []) if isinstance(payload, dict) else []
    candidates = []
    horizon = now + timedelta(hours=72)
    for row in rows:
        if not isinstance(row, dict):
            continue
        event_id = str(row.get("event_id") or "").strip()
        kickoff = _aware_time(row.get("date_event") or row.get("event_date"))
        if not event_id or kickoff is None or not (now < kickoff <= horizon):
            continue
        status = str(row.get("event_status") or row.get("status") or "").upper()
        if any(token in status for token in ("FINAL", "CANCEL", "IN_PROGRESS", "POSTPONED", "ABANDONED")):
            continue
        candidates.append((kickoff, event_id))
    candidates.sort(key=lambda item: (item[0], item[1]))
    return [event_id for _, event_id in candidates[:max(0, int(limit))]]


def _preflight_estimate(payload, sport_id, sport, market_ids, event_count_override=None):
    rows = payload.get(str(sport_id), []) if isinstance(payload, dict) else []
    if not isinstance(rows, list):
        return None, 0
    allowed = set(market_ids)
    estimates = []
    open_counts = []
    for row in rows:
        if not isinstance(row, dict) or str(row.get("id")) not in allowed:
            continue
        if "open_event_count" not in row:
            return None, 0
        try:
            count = max(0, int(row.get("open_event_count") or 0))
        except (TypeError, ValueError):
            return None, 0
        if count:
            if event_count_override is not None:
                count = min(count, max(0, int(event_count_override)))
            if count:
                open_counts.append(count)
                max_participants = MAX_PARTICIPANTS.get(sport, {}).get(str(row.get("id")), 2)
                estimates.append(count * max_participants * len(AFFILIATES))
    if not open_counts:
        return 0, 0
    # Add event and score rows once per event, plus a safety margin.
    base = sum(estimates) + max(open_counts) * 2
    return int(math.ceil(base * 1.10)), max(open_counts)


def _paced_daily_budget(now, usage):
    days_remaining = calendar.monthrange(now.year, now.month)[1] - now.day + 1
    monthly_remaining = max(0, FREE_MONTHLY_BUDGET - int(usage.get("monthly_datapoints", 0)))
    paced = monthly_remaining // max(1, days_remaining)
    return min(FREE_DAILY_BUDGET, max(0, paced))


def _market_subsets(sport, supported_markets):
    """Return full market coverage followed by safe, sport-aware quota fallbacks."""
    subsets = [list(supported_markets)]
    fallbacks = (["2", "3"], ["3"]) if sport == "football" else (["1", "3"], ["1"])
    for fallback in fallbacks:
        subset = [value for value in fallback if value in supported_markets]
        if subset and subset not in subsets:
            subsets.append(subset)
    return subsets


def sync(*, connection=None, api_key=None, now=None, run_number=None,
         sport_id=None, market_ids=None, max_events=None, client=None, usage_path=None, sleep_fn=time.sleep):
    api_key = (api_key or os.getenv("THERUNDOWN_API_KEY", "")).strip()
    now = now or datetime.now(timezone.utc)
    usage_path = usage_path or os.getenv("THERUNDOWN_USAGE_FILE", "therundown_usage.json")
    usage = _load_usage(usage_path, now)
    daily_budget = _paced_daily_budget(now, usage)
    report = {
        "provider": PROVIDER,
        "status": "not_configured" if not api_key else "started",
        "sports_considered": len(SPORT_ROTATION),
        "sports_checked": 0,
        "requests_made": 0,
        "data_points_billed": 0,
        "estimated_datapoints": 0,
        "events_seen": 0,
        "events_received": 0,
        "events_inserted": 0,
        "quotes_received": 0,
        "quotes_inserted": 0,
        "bookmakers_received": [],
        "market_ids_used": [],
        "rejected_quotes": 0,
        "daily_datapoints_before": usage.get("daily_datapoints", 0),
        "monthly_datapoints_before": usage.get("monthly_datapoints", 0),
        "daily_budget": daily_budget,
        "monthly_budget": FREE_MONTHLY_BUDGET,
        "booking_code_attempts": 0,
        "credits_consumed": 0,
        "snapshot_retries": 0,
        "snapshot_retry_improvements": 0,
        "snapshot_retry_skipped_quota": 0,
        "snapshot_retry_errors": 0,
    }
    if not api_key:
        return report

    if sport_id is not None:
        _, start_index = selected_sport(sport_id=sport_id)
        scan_all = False
    elif run_number is not None:
        _, start_index = selected_sport(run_number=run_number)
        scan_all = False
    else:
        # Older persisted pointers may point into secondary sports. Start
        # within the core block each run, while still scanning secondary
        # sports only if no core sport has open markets.
        start_index = int(usage.get("next_rotation_index", 0)) % CORE_ROTATION_COUNT
        scan_all = True

    requested_market_ids = (
        [str(item).strip() for item in market_ids if str(item).strip()]
        if market_ids is not None else [
            item.strip() for item in os.getenv("THERUNDOWN_MARKET_IDS", "1,2,3").split(",")
            if item.strip()
        ]
    )
    affiliate_ids = os.getenv("THERUNDOWN_AFFILIATE_IDS", "19,22,23")
    owns_client = client is None
    http = client or httpx.Client(timeout=20.0)
    db = connection or connect()
    try:
        try:
            chosen = None
            last_index = start_index
            attempts = len(SPORT_ROTATION) if scan_all else 1

            for attempt in range(attempts):
                index = (start_index + attempt) % len(SPORT_ROTATION)
                selected = SPORT_ROTATION[index]
                provider_sport_id, sport, competition_id, competition_name = selected
                supported_markets = [
                    market_id for market_id in requested_market_ids
                    if market_id in MARKET_BY_SPORT[sport]
                ]
                if not supported_markets:
                    last_index = (index + 1) % len(SPORT_ROTATION)
                    continue

                target_sport_id, target_day = _upcoming_sport_date(
                    http, provider_sport_id, api_key=api_key, now=now,
                    usage=usage, usage_path=usage_path, report=report, sleep_fn=sleep_fn,
                )
                market_url = "%s/sports/%s/markets/%s" % (BASE_URL, target_sport_id, target_day)
                market_params = {
                    "offset": "0",
                    "market_ids": ",".join(supported_markets),
                    "affiliate_ids": affiliate_ids,
                    "hide_closed_markets": "1",
                    "include_counts": "1",
                }
                sleep_fn(1.1)  # Respect the Free plan's one-request-per-second limit.
                market_response = http.get(
                    market_url, params=market_params,
                    headers={"X-TheRundown-Key": api_key},
                )
                report["requests_made"] += 1
                report["sports_checked"] += 1
                usage["requests"] = int(usage.get("requests", 0)) + 1
                usage["last_preflight_at"] = datetime.now(timezone.utc).isoformat()
                last_index = (index + 1) % len(SPORT_ROTATION)
                usage["next_rotation_index"] = last_index
                _write_usage(usage_path, usage)
                market_response.raise_for_status()
                market_payload = market_response.json()

                scheduled_event_ids = None
                if max_events is not None:
                    schedule_url = "%s/sports/%s/schedule" % (BASE_URL_V1, target_sport_id)
                    sleep_fn(1.1)
                    schedule_response = http.get(
                        schedule_url,
                        params={"from": target_day, "limit": "100", "sort": "asc"},
                        headers={"X-TheRundown-Key": api_key},
                    )
                    report["requests_made"] += 1
                    usage["requests"] = int(usage.get("requests", 0)) + 1
                    usage["last_schedule_at"] = datetime.now(timezone.utc).isoformat()
                    _write_usage(usage_path, usage)
                    schedule_response.raise_for_status()
                    scheduled_event_ids = _upcoming_event_ids(
                        schedule_response.json(), now=now, limit=max_events,
                    )
                    if not scheduled_event_ids:
                        report.update({
                            "status": "no_events",
                            "sport": sport,
                            "sport_id": target_sport_id,
                            "target_date": target_day,
                            "event_ids": [],
                        })
                        return report

                # Prefer every configured market. If quota is tight, preserve
                # winner+totals for non-football sports; for football preserve
                # Asian handicap+totals and avoid 1X2-only fallbacks.
                market_subsets = _market_subsets(sport, supported_markets)

                chosen_subset = None
                chosen_estimate = None
                event_count = 0
                selected_event_ids = scheduled_event_ids
                # Request a wider candidate schedule, then spend only the
                # number of event snapshots that fit the live daily/monthly
                # quota. This avoids discarding an entire sport snapshot when
                # the maximum event batch is too expensive.
                candidate_limits = (
                    [None] if scheduled_event_ids is None
                    else list(range(len(scheduled_event_ids), 0, -1))
                )
                for subset in market_subsets:
                    for candidate_limit in candidate_limits:
                        estimate, open_events = _preflight_estimate(
                            market_payload, target_sport_id, sport, subset,
                            event_count_override=candidate_limit,
                        )
                        if estimate is None:
                            report.update({
                                "status": "quota_estimate_unavailable",
                                "sport": sport,
                                "sport_id": target_sport_id,
                                "target_date": target_day,
                            })
                            return report
                        if estimate == 0 or open_events == 0:
                            continue
                        daily_used = int(usage.get("daily_datapoints", 0))
                        monthly_used = int(usage.get("monthly_datapoints", 0))
                        daily_budget = _paced_daily_budget(now, usage)
                        if daily_used + estimate <= daily_budget and monthly_used + estimate <= FREE_MONTHLY_BUDGET:
                            chosen_subset = subset
                            chosen_estimate = estimate
                            event_count = open_events
                            if scheduled_event_ids is not None:
                                selected_event_ids = scheduled_event_ids[:open_events]
                            break
                    if chosen_subset is not None:
                        break

                if chosen_subset is None:
                    # If this sport has open markets but even winner-only
                    # exceeds the paced budget, do not make a billed request.
                    all_estimate, all_events = _preflight_estimate(
                        market_payload, target_sport_id, sport, supported_markets,
                        event_count_override=(len(scheduled_event_ids) if scheduled_event_ids is not None else None),
                    )
                    if all_events:
                        report.update({
                            "status": "quota_budget_reached",
                            "sport": sport,
                            "sport_id": target_sport_id,
                            "target_date": target_day,
                            "daily_remaining": max(0, daily_budget - int(usage.get("daily_datapoints", 0))),
                            "monthly_remaining": max(0, FREE_MONTHLY_BUDGET - int(usage.get("monthly_datapoints", 0))),
                            "estimated_datapoints": all_estimate or 0,
                        })
                        return report
                    # No open events in this sport: scan the next registered sport.
                    continue

                chosen = (
                    selected, index, chosen_subset, chosen_estimate, event_count,
                    target_sport_id, target_day, selected_event_ids,
                )
                break

            if chosen is None:
                usage["next_rotation_index"] = (start_index + 1) % len(SPORT_ROTATION)
                _write_usage(usage_path, usage)
                report["status"] = "no_events"
                return report

            selected, rotation_index, market_ids, estimate, event_count, target_sport_id, target_day, scheduled_event_ids = chosen
            provider_sport_id, sport, competition_id, competition_name = selected
            report.update({
                "sport_id": target_sport_id,
                "base_sport_id": provider_sport_id,
                "target_date": target_day,
                "sport": sport,
                "competition_id": competition_id,
                "competition": competition_name,
                "rotation_index": rotation_index,
                "market_ids_used": market_ids,
                "estimated_datapoints": estimate,
                "open_events_estimated": event_count,
                "event_ids": scheduled_event_ids or [],
            })

            params = {
                "market_ids": ",".join(market_ids),
                "affiliate_ids": affiliate_ids,
                "main_line": "true",
                "hide_closed": "true",
            }
            usage_accounted = False
            if scheduled_event_ids is not None:
                payload = {"events": []}
                billed = 0
                header_values = []
                per_event_estimate = int(math.ceil(estimate / max(1, len(scheduled_event_ids))))
                for event_id in scheduled_event_ids:
                    sleep_fn(1.1)  # Free plan: maximum one request per second.
                    response = http.get(
                        "%s/events/%s" % (BASE_URL, event_id),
                        params=params,
                        headers={"X-TheRundown-Key": api_key},
                    )
                    report["requests_made"] += 1
                    report["http_status"] = response.status_code
                    response.raise_for_status()
                    delay_header = response.headers.get("X-Data-Delay-Seconds")
                    try:
                        delay_seconds = int(delay_header) if delay_header is not None else None
                    except (TypeError, ValueError):
                        delay_seconds = None
                    header_points = response.headers.get("X-Datapoints")
                    try:
                        event_billed = int(header_points) if header_points is not None else per_event_estimate
                    except (TypeError, ValueError):
                        event_billed = per_event_estimate
                    # Persist each billed event immediately so a later failed
                    # request cannot erase already-consumed Free-plan usage.
                    usage["daily_datapoints"] = int(usage.get("daily_datapoints", 0)) + event_billed
                    usage["monthly_datapoints"] = int(usage.get("monthly_datapoints", 0)) + event_billed
                    usage["requests"] = int(usage.get("requests", 0)) + 1
                    usage["last_sync_at"] = now.isoformat()
                    usage["last_sport_id"] = target_sport_id
                    usage["last_data_points"] = event_billed
                    _write_usage(usage_path, usage)
                    billed += event_billed
                    header_values.append(header_points)
                    if delay_seconds != 300:
                        report.update({
                            "status": "free_plan_delay_not_confirmed",
                            "data_delay_seconds": delay_seconds,
                            "data_points_billed": billed,
                            "error": "TheRundown event response did not confirm the 300-second Free plan delay.",
                        })
                        return report
                    body = response.json()
                    rows = body.get("events") if isinstance(body, dict) else None
                    if not isinstance(rows, list):
                        event_row = body.get("event") if isinstance(body, dict) else None
                        if isinstance(event_row, dict):
                            rows = [event_row]
                        elif isinstance(body, dict) and body.get("event_id"):
                            rows = [body]
                        else:
                            raise ValueError("TheRundown event detail response is malformed")

                    # Retry a partial main winner market once within the free-plan
                    # quota. Keep the better whole response; never mix snapshots.
                    if "1" in market_ids and len(rows) == 1:
                        original_event = rows[0]
                        original_coverage = _winner_market_coverage(original_event, sport, now)
                        if original_coverage[0] < len(AFFILIATES):
                            retry_estimate = max(1, event_billed or per_event_estimate)
                            daily_remaining = daily_budget - int(usage.get("daily_datapoints", 0))
                            monthly_remaining = FREE_MONTHLY_BUDGET - int(usage.get("monthly_datapoints", 0))
                            if daily_remaining >= retry_estimate and monthly_remaining >= retry_estimate:
                                sleep_fn(1.1)
                                try:
                                    retry_response = http.get(
                                        "%s/events/%s" % (BASE_URL, event_id),
                                        params=params,
                                        headers={"X-TheRundown-Key": api_key},
                                    )
                                    report["requests_made"] += 1
                                    retry_response.raise_for_status()
                                    retry_delay = retry_response.headers.get("X-Data-Delay-Seconds")
                                    retry_points_header = retry_response.headers.get("X-Datapoints")
                                    try:
                                        retry_points = int(retry_points_header) if retry_points_header is not None else per_event_estimate
                                    except (TypeError, ValueError):
                                        retry_points = per_event_estimate
                                    retry_points = max(0, retry_points)
                                    usage["daily_datapoints"] = int(usage.get("daily_datapoints", 0)) + retry_points
                                    usage["monthly_datapoints"] = int(usage.get("monthly_datapoints", 0)) + retry_points
                                    usage["requests"] = int(usage.get("requests", 0)) + 1
                                    usage["last_sync_at"] = now.isoformat()
                                    usage["last_sport_id"] = target_sport_id
                                    usage["last_data_points"] = retry_points
                                    _write_usage(usage_path, usage)
                                    billed += retry_points
                                    header_values.append(retry_points_header)
                                    report["snapshot_retries"] += 1
                                    if retry_delay == "300":
                                        retry_body = retry_response.json()
                                        retry_rows = retry_body.get("events") if isinstance(retry_body, dict) else None
                                        if not isinstance(retry_rows, list):
                                            retry_event = retry_body.get("event") if isinstance(retry_body, dict) else None
                                            retry_rows = [retry_event] if isinstance(retry_event, dict) else (
                                                [retry_body] if isinstance(retry_body, dict) and retry_body.get("event_id") else []
                                            )
                                        retry_rows = [item for item in retry_rows if isinstance(item, dict)]
                                        if len(retry_rows) == 1:
                                            retry_coverage = _winner_market_coverage(retry_rows[0], sport, now)
                                            if retry_coverage > original_coverage:
                                                rows = retry_rows
                                                report["snapshot_retry_improvements"] += 1
                                except (httpx.HTTPError, ValueError, TypeError):
                                    report["snapshot_retry_errors"] += 1
                            else:
                                report["snapshot_retry_skipped_quota"] += 1
                    payload["events"].extend(row for row in rows if isinstance(row, dict))
                delay_seconds = 300
                header_points = ",".join(str(value) for value in header_values if value is not None)
                report["data_points_billed"] = billed
                report["data_points_header"] = header_points
                report["data_points_source"] = (
                    "X-Datapoints" if all(value is not None for value in header_values)
                    else "conservative_preflight_estimate"
                )
                usage_accounted = True
            else:
                sleep_fn(1.1)  # Free plan: maximum one request per second.
                url = "%s/sports/%s/events/%s" % (BASE_URL, target_sport_id, target_day)
                params["offset"] = "0"
                response = http.get(url, params=params, headers={"X-TheRundown-Key": api_key})
                report["requests_made"] += 1
                report["http_status"] = response.status_code
                response.raise_for_status()
                payload = response.json()
                delay_header = response.headers.get("X-Data-Delay-Seconds")
                try:
                    delay_seconds = int(delay_header) if delay_header is not None else None
                except (TypeError, ValueError):
                    delay_seconds = None
                report["data_delay_seconds"] = delay_seconds
                # The free plan is 5-minute delayed. Refuse to ingest an
                # unknown or paid-plan response rather than silently using it.
                if delay_seconds != 300:
                    report.update({
                        "status": "free_plan_delay_not_confirmed",
                        "error": "TheRundown response did not confirm the 300-second Free plan delay.",
                    })
                    return report
                fetched_at = now - timedelta(seconds=delay_seconds)
            fetched_at = now - timedelta(seconds=delay_seconds)
            report["data_delay_seconds"] = delay_seconds
            normalized = normalize_snapshot(
                payload,
                sport_id=target_sport_id,
                sport=sport,
                competition_id=competition_id,
                competition_name=competition_name,
                fetched_at=fetched_at,
                now=now,
                market_ids=market_ids,
            )
            if not usage_accounted:
                header_points = response.headers.get("X-Datapoints")
                try:
                    billed = int(header_points) if header_points is not None else estimate
                except (TypeError, ValueError):
                    billed = estimate
            report.update({
                "status": "ingested" if normalized["quotes"] else (
                    "no_fresh_quotes" if normalized["events"] else "no_events"
                ),
                "events_seen": normalized["events_seen"],
                "events_received": len(normalized["events"]),
                "quotes_received": len(normalized["quotes"]),
                "bookmakers_received": normalized["bookmakers_received"],
                "rejected_quotes": normalized["rejected_quotes"],
                "data_points_billed": billed,
                "data_points_header": header_points,
                "data_points_source": "X-Datapoints" if header_points is not None else "conservative_preflight_estimate",
            })
            event_results = [record_event(db, row, commit=False) for row in normalized["events"]]
            quote_results = [record_market_quote(db, row, commit=False) for row in normalized["quotes"]]
            db.commit()
            report["events_inserted"] = sum(row["inserted"] for row in event_results)
            report["quotes_inserted"] = sum(row["inserted"] for row in quote_results)
            if not usage_accounted:
                daily_used = int(usage.get("daily_datapoints", 0))
                monthly_used = int(usage.get("monthly_datapoints", 0))
                usage["daily_datapoints"] = daily_used + billed
                usage["monthly_datapoints"] = monthly_used + billed
                usage["requests"] = int(usage.get("requests", 0)) + 1
            usage["last_sync_at"] = fetched_at.isoformat()
            usage["last_sport_id"] = provider_sport_id
            usage["last_data_points"] = billed
            usage["next_rotation_index"] = (rotation_index + 1) % len(SPORT_ROTATION)
            _write_usage(usage_path, usage)
        except httpx.HTTPStatusError as exc:
            report.update({
                "status": "rate_limited" if exc.response.status_code == 429 else "provider_error",
                "http_status": exc.response.status_code,
                "error": "TheRundown request returned HTTP %s" % exc.response.status_code,
            })
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            db.rollback()
            report.update({
                "status": "provider_error",
                "error": "TheRundown sync failed: %s" % type(exc).__name__,
            })
    finally:
        if owns_client:
            http.close()
        if connection is None:
            db.close()
    return report

CORE_SNAPSHOT_CONFIG = (
    (4, ("1", "2", "3"), 6),   # NBA: moneyline, spread and totals; preflight chooses affordable coverage
    (6, ("1", "2", "3"), 6),   # NHL: moneyline, puck line and totals
    (38, ("1", "2", "3"), 3), # ATP Tour: winner, game handicap and total games
    (39, ("1", "2", "3"), 3), # WTA Tour: winner, game handicap and total games
    (13, ("1", "2", "3"), 3), # Bundesliga: 1X2, Asian handicap and totals; 1X2 remains retired from slips
)
# Candidate caps deliberately exceed the old 2/1-event limits. Each sport
# selects the largest event batch that fits the live paced daily and monthly
# free-tier budgets; no quota is bypassed and no paid/realtime data is used.
CORE_FIXED_SPORT_IDS = tuple(row[0] for row in CORE_SNAPSHOT_CONFIG)
CORE_ROTATION_SLOT_COUNT = len(CORE_FIXED_SPORT_IDS)


def _core_sport_for_slot(slot):
    """Return a core sport ID for compatibility with rotation callers."""
    return CORE_FIXED_SPORT_IDS[int(slot) % len(CORE_FIXED_SPORT_IDS)]


def sync_core_set(*, sync_fn=None, now=None, usage_path=None):
    """Refresh the five core snapshots plus one quota-guarded rotating league.

    The five core snapshots keep NBA, NHL, ATP, WTA and Bundesliga fresh on
    every 15-minute cycle. One additional competition rotates through the
    remaining registered sports and leagues. It uses only the winner market
    and at most two fixtures; the existing daily/monthly preflight may skip
    it when the Free-plan budget is tight. Core snapshots always run first.
    """
    sync_fn = sync_fn or sync
    effective_now = now or datetime.now(timezone.utc)
    effective_usage_path = usage_path or os.getenv("THERUNDOWN_USAGE_FILE", "therundown_usage.json")

    def run_snapshot(**kwargs):
        if now is not None:
            kwargs["now"] = now
        if usage_path is not None:
            kwargs["usage_path"] = usage_path
        return dict(sync_fn(**kwargs))

    snapshots = []
    for sport_id, market_ids, max_events in CORE_SNAPSHOT_CONFIG:
        snapshots.append(run_snapshot(
            sport_id=sport_id,
            market_ids=list(market_ids),
            max_events=max_events,
        ))

    secondary_count = max(0, len(SPORT_ROTATION) - CORE_ROTATION_COUNT)
    secondary_rotation_index = 0
    secondary_snapshot = None
    secondary_row = None
    if secondary_count:
        usage = _load_usage(effective_usage_path, effective_now)
        secondary_rotation_index = int(
            usage.get("secondary_rotation_index", 0) or 0
        ) % secondary_count
        secondary_slot = CORE_ROTATION_COUNT + secondary_rotation_index
        secondary_row = SPORT_ROTATION[secondary_slot]
        secondary_market_ids = list(MARKET_BY_SPORT.get(secondary_row[1], {"1": "winner"}))
        secondary_snapshot = run_snapshot(
            run_number=secondary_slot,
            market_ids=secondary_market_ids,
            max_events=2,
        )
        snapshots.append(secondary_snapshot)

        # Keep a separate pointer: the core snapshots intentionally update
        # next_rotation_index, but must not reset the secondary league cycle.
        usage = _load_usage(effective_usage_path, effective_now)
        usage["secondary_rotation_index"] = (secondary_rotation_index + 1) % secondary_count
        usage["secondary_last_sport_id"] = secondary_row[0]
        usage["secondary_last_attempt_at"] = effective_now.isoformat()
        _write_usage(effective_usage_path, usage)

    sum_keys = (
        "sports_checked", "requests_made", "data_points_billed",
        "estimated_datapoints", "events_seen", "events_received",
        "events_inserted", "quotes_received", "quotes_inserted",
        "rejected_quotes", "snapshot_retries", "snapshot_retry_improvements",
        "snapshot_retry_skipped_quota", "snapshot_retry_errors",
    )
    aggregate = {
        key: sum(int(snapshot.get(key, 0) or 0) for snapshot in snapshots)
        for key in sum_keys
    }
    statuses = [str(snapshot.get("status", "provider_error")) for snapshot in snapshots]
    if all(value == "ingested" for value in statuses):
        status = "ingested"
    elif any(value in {"provider_error", "rate_limited"} for value in statuses):
        status = "provider_error"
    elif any(value == "ingested" for value in statuses) and any(value == "quota_budget_reached" for value in statuses):
        status = "partial_quota_budget"
    elif any(value == "ingested" for value in statuses):
        status = "ingested"
    elif all(value == "not_configured" for value in statuses):
        status = "not_configured"
    elif all(value == "quota_budget_reached" for value in statuses):
        status = "quota_budget_reached"
    elif any(value == "quota_budget_reached" for value in statuses):
        status = "partial_quota_budget"
    elif any(value == "no_fresh_quotes" for value in statuses):
        status = "no_fresh_quotes"
    elif all(value == "no_events" for value in statuses):
        status = "no_events"
    else:
        status = "provider_error"

    core_rows = [
        next(row for row in SPORT_ROTATION if row[0] == sport_id)
        for sport_id, _, _ in CORE_SNAPSHOT_CONFIG
    ]
    rows = core_rows + ([secondary_row] if secondary_row else [])
    aggregate.update({
        "provider": PROVIDER,
        "status": status,
        "sport": ",".join(sorted({row[1] for row in rows})),
        "competition": ",".join(row[3] for row in rows),
        "sport_ids": [row[0] for row in rows],
        "sports_considered": len({row[1] for row in rows}),
        "competitions_considered": len(rows),
        "registered_competitions_available": len(SPORT_ROTATION),
        "core_snapshot_count": len(CORE_SNAPSHOT_CONFIG),
        "secondary_snapshot_attempted": secondary_snapshot is not None,
        "secondary_sport_id": secondary_row[0] if secondary_row else None,
        "secondary_competition_id": secondary_row[2] if secondary_row else None,
        "secondary_status": secondary_snapshot.get("status") if secondary_snapshot else None,
        "secondary_rotation_index_before": secondary_rotation_index,
        "secondary_rotation_index_after": (
            (secondary_rotation_index + 1) % secondary_count if secondary_count else None
        ),
        "rotation_slot": effective_now.strftime("%Y%m%d%H%M"),
        "snapshots": snapshots,
        "bookmakers_received": sorted({
            name for snapshot in snapshots
            for name in snapshot.get("bookmakers_received", [])
        }),
        "market_ids_used": sorted({
            str(market_id) for snapshot in snapshots
            for market_id in snapshot.get("market_ids_used", [])
        }),
        "daily_datapoints_before": min(
            (int(snapshot.get("daily_datapoints_before", 0) or 0) for snapshot in snapshots),
            default=0,
        ),
        "monthly_datapoints_before": min(
            (int(snapshot.get("monthly_datapoints_before", 0) or 0) for snapshot in snapshots),
            default=0,
        ),
        "daily_budget": min(
            (int(snapshot.get("daily_budget", 0) or 0) for snapshot in snapshots),
            default=0,
        ),
        "monthly_budget": FREE_MONTHLY_BUDGET,
        "booking_code_attempts": 0,
        "credits_consumed": 0,
    })
    return aggregate


def main():
    report = sync_core_set()
    target = os.getenv("THERUNDOWN_SYNC_REPORT", "therundown_sync.json")
    Path(target).write_text(json.dumps(report, indent=2, sort_keys=True))
    print(json.dumps(report, sort_keys=True))
    if report.get("status") == "provider_error":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
