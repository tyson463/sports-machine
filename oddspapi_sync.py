"""Quota-aware OddsPapi v4 ingestion into Sports Machine's normalized store.

The free-plan scheduler keeps football in every daily run and rotates one
additional sport. It requests at most one fixture per sport to preserve quota.
Each odds response contains multiple bookmakers and markets. Unknown
competitions and unsupported market shapes are skipped.
"""
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from sport_market_registry import COMPETITIONS, SPORTS
from sports_market_store import connect, record_event, record_market_quote

BASE_URL = "https://api.oddspapi.io/v4"
PROVIDER = "oddspapi"
SPORT_ROTATION = [
    # Football is selected on every refresh; this list rotates the other sports.
    (10, "football"), (11, "basketball"), (12, "tennis"),
    (13, "baseball"), (14, "american_football"), (38, "lacrosse"),
    (20, "mma"), (21, "boxing"), (22, "handball"),
    (26, "rugby"), (27, "cricket"), (31, "aussie_rules"),
    (15, "ice_hockey"),
]
DEFAULT_REQUEST_BUDGET = 6
DEFAULT_MAX_ODDS_REQUESTS = 1
DEFAULT_SPORTS_PER_RUN = 2
DEFAULT_FIXTURES_PER_SPORT = 1
ALIASES = {
    "eng_premier_league": {"premier league", "english premier league"},
    "eng_championship": {"championship", "efl championship"},
    "esp_la_liga": {"laliga", "la liga"},
    "ita_serie_a": {"serie a", "italian serie a"},
    "ger_bundesliga": {"bundesliga", "1 bundesliga"},
    "fra_ligue_1": {"ligue 1", "ligue 1 uber eats"},
    "ned_eredivisie": {"eredivisie"},
    "por_primeira_liga": {"primeira liga", "liga portugal"},
    "sco_premiership": {"scottish premiership", "premiership"},
    "uefa_champions_league": {"uefa champions league", "champions league"},
    "uefa_europa_league": {"uefa europa league", "europa league"},
    "ken_premier_league": {"kenyan premier league", "fkf premier league"},
    "bra_serie_a": {"brasileirao serie a", "serie a"},
    "arg_primera": {"primera division", "argentina primera division"},
    "usa_mls": {"major league soccer", "mls"},
    "jpn_j1": {"j1 league", "j league"},
    "sau_pro_league": {"saudi pro league", "roshn saudi league"},
    "tur_super_lig": {"super lig", "süper lig"},
    "nba": {"nba"},
    "wnba": {"wnba"},
    "euroleague": {"euroleague"},
    "ncaa_mens": {"ncaa basketball", "ncaa men's basketball"},
    "ncaa_womens": {"ncaa women's basketball", "wncaab"},
    "atp_tour": {"atp", "atp tour"},
    "wta_tour": {"wta", "wta tour"},
    "grand_slams": {
        "grand slam", "grand slams", "australian open",
        "french open", "roland garros", "wimbledon", "us open",
    },
    "mlb": {"mlb", "major league baseball"},
    "nhl": {"nhl", "national hockey league"},
    "nfl": {"nfl", "national football league"},
    "cricket_ipl": {"indian premier league", "ipl"},
    "cricket_big_bash": {"big bash league", "big bash"},
    "cricket_test_match": {"test matches", "test cricket"},
    "cricket_international_t20": {"international t20", "t20 internationals"},
    "cricket_odi": {"one day internationals", "odi"},
    "cricket_psl": {"pakistan super league", "psl"},
    "rugby_league_nrl": {"national rugby league", "nrl"},
    "rugby_league_nrlw": {"nrl women"},
    "rugby_union_six_nations": {"six nations", "six nations championship"},
    "handball_germany_bundesliga": {"handball bundesliga", "bundesliga"},
    "aussierules_afl": {"australian football league", "afl"},
    "aussierules_aflw": {"afl women", "aflw"},
    "lacrosse_pll": {"premier lacrosse league", "pll"},
    "lacrosse_ncaa": {"ncaa lacrosse"},
    "mma_mixed_martial_arts": {"mma", "mixed martial arts"},
    "boxing_boxing": {"boxing"},
}


def _norm(value):
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").casefold()).strip()


def map_competition(sport, tournament_name, category_name=""):
    """Map only an exact tournament alias with a compatible country/category."""
    tournament = _norm(tournament_name)
    category = _norm(category_name)
    candidates = []
    for competition_id, item in COMPETITIONS.items():
        if item["sport"] != sport:
            continue
        aliases = ALIASES.get(competition_id, set()) | {item["name"]}
        if tournament in {_norm(value) for value in aliases}:
            candidates.append((competition_id, item))
    if not candidates:
        return None

    def category_matches(region):
        region_key = _norm(region)
        if region_key == "international":
            return True
        aliases = {
            "united states": {"united states", "usa", "us"},
            "north america": {"north america", "united states", "usa", "us", "canada"},
            "t rkiye": {"t rkiye", "turkey", "turkiye"},
            "europe": {"europe", "international clubs", "international"},
            "netherlands": {"netherlands", "holland"},
        }.get(region_key, {region_key})
        return bool(category) and any(
            alias == category or alias in category or category in alias
            for alias in aliases
        )

    # International competitions often have a broad "International" category.
    # Regional leagues must match their country so a Lebanese/other Premier
    # League cannot be mislabeled as England's Premier League.
    matching = [
        key for key, item in candidates
        if category_matches(item["region"])
    ]
    if len(matching) == 1:
        return matching[0]
    return None

def _market_name(sport, market_type, period=""):
    kind = _norm(market_type).replace(" ", "")
    period_norm = _norm(period)
    if kind == "1x2":
        return "1x2" if sport == "football" else None
    if kind in {"moneyline", "gamewinner", "matchwinner"}:
        preferred = {
            "basketball": "moneyline", "baseball": "moneyline",
            "ice_hockey": "moneyline", "american_football": "moneyline",
            "tennis": "match_winner", "cricket": "match_winner",
            "handball": "match_winner", "rugby_league": "match_winner",
            "rugby_union": "match_winner", "aussie_rules": "match_winner",
            "mma": "fight_winner", "boxing": "fight_winner",
            "lacrosse": "match_winner",
        }.get(sport)
        return preferred if preferred in SPORTS.get(sport, {}).get("markets", []) else None
    if kind in {"bothteamsscore", "bothteamstoscore"}:
        return "both_teams_to_score" if sport == "football" else None
    if kind == "doublechance":
        return "double_chance" if sport == "football" else None
    if kind == "drawnobet":
        return "draw_no_bet" if sport == "football" else None
    if kind.startswith("spread") or kind in {"asianhandicap", "handicap", "puckline", "runline", "gamehandicap", "pointspread"}:
        preferred = {
            "football": "asian_handicap",
            "basketball": "spread",
            "baseball": "run_line",
            "ice_hockey": "puck_line",
            "american_football": "point_spread",
            "tennis": "game_handicap",
            "rugby_league": "handicap",
            "rugby_union": "handicap",
            "handball": "handicap",
            "aussie_rules": "handicap",
        }.get(sport)
        return preferred if preferred in SPORTS.get(sport, {}).get("markets", []) else None
    if kind.startswith("totals"):
        if "corner" in kind:
            return "corners" if sport == "football" else None
        if "booking" in kind or "card" in kind:
            return "cards" if sport == "football" else None
        if sport == "football":
            return "totals"
        if sport == "basketball":
            return "quarter_totals" if "quarter" in period_norm else "game_totals"
        if sport == "tennis":
            return "total_games"
        if sport == "baseball":
            return "game_totals"
        if sport == "ice_hockey":
            return "period_totals" if period_norm not in {"", "fulltime", "match"} else "game_totals"
        if sport in {"cricket", "rugby_league", "rugby_union", "handball", "aussie_rules"}:
            return "match_totals"
    return None


def _selection(outcome_name, market, participant_a, participant_b):
    label = str(outcome_name or "").strip()
    value = _norm(label)
    if market == "1x2":
        if value in {"1", "home", "home win", _norm(participant_a)}:
            return participant_a
        if value in {"x", "draw", "tie"}:
            return "Draw"
        if value in {"2", "away", "away win", _norm(participant_b)}:
            return participant_b
    if market in {"moneyline", "match_winner", "fight_winner"}:
        if value in {"1", "home", "home win", "team 1", "player 1", "participant 1", _norm(participant_a)}:
            return participant_a
        if value in {"2", "away", "away win", "team 2", "player 2", "participant 2", _norm(participant_b)}:
            return participant_b
        if value in {"x", "draw", "tie"}:
            return "Draw"
    if market == "double_chance":
        if value in {"1x", "1 x", "home or draw", "home/draw"}:
            return "1X"
        if value in {"12", "1 2", "home or away", "home/away"}:
            return "12"
        if value in {"x2", "x 2", "draw or away", "draw/away"}:
            return "X2"
    if market == "draw_no_bet":
        if value in {"1", "home", "home team", _norm(participant_a)}:
            return participant_a
        if value in {"2", "away", "away team", _norm(participant_b)}:
            return participant_b
    if market in {"asian_handicap", "spread", "point_spread", "run_line", "puck_line", "game_handicap", "handicap"}:
        if value in {"1", "home", "home team", "team 1", "participant 1", _norm(participant_a)} or value.startswith(("home ", "team 1 ", "participant 1 ", _norm(participant_a) + " ")):
            return participant_a
        if value in {"2", "away", "away team", "team 2", "participant 2", _norm(participant_b)} or value.startswith(("away ", "team 2 ", "participant 2 ", _norm(participant_b) + " ")):
            return participant_b
    if market in {"totals", "game_totals", "match_totals", "total_games", "quarter_totals", "period_totals", "corners", "cards"}:
        if value.startswith("over") or value == "o":
            return "Over"
        if value.startswith("under") or value == "u":
            return "Under"
    if market == "both_teams_to_score":
        if value in {"yes", "y"}:
            return "Yes"
        if value in {"no", "n"}:
            return "No"
    return None


def _active_subscription(account):
    subscriptions = account.get("subscriptions", []) if isinstance(account, dict) else []
    active = [item for item in subscriptions if isinstance(item, dict) and item.get("is_active")]
    if not active:
        return None
    return max(active, key=lambda item: int(item.get("request_limit") or 0))


def _get(client, path, params, api_key):
    response = client.get(
        f"{BASE_URL}/{path}",
        params={**params, "apiKey": api_key},
    )
    if isinstance(client, httpx.Client):
        cooldown = 2.1 if path == "fixtures" else (0.6 if path == "odds" else 1.1)
        time.sleep(cooldown)
    if response.status_code == 429:
        retry_ms = 2500
        try:
            body = response.json()
            error = body.get("error", {}) if isinstance(body, dict) else {}
            retry_ms = int(error.get("retryMs") or retry_ms)
        except (ValueError, TypeError):
            pass
        if isinstance(client, httpx.Client):
            time.sleep(max(2.1, retry_ms / 1000 + 0.25))
            response = client.get(
                f"{BASE_URL}/{path}",
                params={**params, "apiKey": api_key},
            )
            time.sleep(2.1 if path == "fixtures" else (0.6 if path == "odds" else 1.1))
    if response.status_code >= 400:
        detail = None
        try:
            body = response.json()
            error = body.get("error", {}) if isinstance(body, dict) else {}
            detail = error.get("code") or error.get("message")
        except ValueError:
            pass
        if path == "fixtures" and response.status_code == 404 and detail == "FIXTURE_NOT_FOUND":
            return []
        raise RuntimeError(f"OddsPapi {path} failed (HTTP {response.status_code}; {detail or 'provider error'})")
    return response.json()


def _selected_sports(now, limit=2, secondary_sport=None):
    """Always refresh football; rotate basketball, tennis and ice hockey frequently."""
    window = max(1, min(int(limit), len(SPORT_ROTATION)))
    football = next(item for item in SPORT_ROTATION if item[1] == "football")
    others = [item for item in SPORT_ROTATION if item != football]
    if window == 1:
        return [football]
    if secondary_sport:
        requested = str(secondary_sport).strip().lower()
        match = next((item for item in others if item[1] == requested), None)
        if match is None:
            raise ValueError(f"Unsupported secondary sport override: {requested}")
        return [football, match, *[item for item in others if item != match][:window - 2]]

    # Interleave the three core sports with long-tail sports. This gives
    # tennis and ice hockey a four-day maximum refresh interval without
    # starving the rest of the supported sports on the free request cap.
    priority_names = ("basketball", "tennis", "ice_hockey")
    priority = [item for name in priority_names for item in others if item[1] == name]
    long_tail = [item for item in others if item[1] not in priority_names]
    rotation = []
    for index in range(max(len(priority), len(long_tail))):
        rotation.append(priority[index % len(priority)])
        if index < len(long_tail):
            rotation.append(long_tail[index])
    slot = now.date().toordinal()
    start = (slot * (window - 1)) % len(rotation)
    rotated = rotation[start:] + rotation[:start]
    selected = []
    for item in rotated:
        if item not in selected:
            selected.append(item)
        if len(selected) >= window - 1:
            break
    return [football, *selected]


def _fixture_window(eligible, offset=0, limit=1):
    start = max(0, int(offset))
    size = max(0, int(limit))
    return eligible[start:start + size]


def _catalogue_index(markets):
    return {
        str(item.get("marketId")): item
        for item in markets
        if isinstance(item, dict) and item.get("marketId") is not None
    }


def _extract_quotes(fixture, market_catalogue, competition_id, sport):
    """Return active, timestamped normalized quote rows from one fixture response."""
    quotes = []
    participant_a = fixture.get("participant1Name")
    participant_b = fixture.get("participant2Name")
    fixture_id = fixture.get("fixtureId")
    fallback_stamp = fixture.get("updatedAt") or fixture.get("startTime")
    bookmaker_odds = fixture.get("bookmakerOdds") or {}
    if not all(isinstance(value, str) and value.strip() for value in (participant_a, participant_b, fixture_id)):
        return quotes
    seen_bookmaker_signatures = set()
    for bookmaker, bookmaker_data in bookmaker_odds.items():
        if not isinstance(bookmaker_data, dict) or not bookmaker_data.get("bookmakerIsActive", True):
            continue
        if bookmaker_data.get("suspended"):
            continue
        markets = bookmaker_data.get("markets") or {}
        for market_id, market_data in markets.items():
            metadata = market_catalogue.get(str(market_id))
            if not isinstance(metadata, dict) or not market_data.get("marketActive", True):
                continue
            if int(metadata.get("sportId", -1)) != int(fixture.get("sportId", -2)):
                continue
            normalized_market = _market_name(sport, metadata.get("marketType", ""), metadata.get("period", ""))
            if not normalized_market or normalized_market not in SPORTS[sport]["markets"]:
                continue
            handicap = metadata.get("handicap")
            try:
                point = float(handicap) if handicap is not None else None
            except (TypeError, ValueError):
                point = None
            outcomes = market_data.get("outcomes") or {}
            book_prices = []
            for outcome_id, outcome_data in outcomes.items():
                outcome_meta = next(
                    (row for row in metadata.get("outcomes", [])
                     if str(row.get("outcomeId")) == str(outcome_id)),
                    None,
                )
                if not isinstance(outcome_meta, dict):
                    continue
                selection = _selection(
                    outcome_meta.get("outcomeName"), normalized_market,
                    participant_a, participant_b,
                )
                if not selection:
                    continue
                players = outcome_data.get("players") or {}
                for player_id, player in players.items():
                    if str(player_id) != "0" or not isinstance(player, dict) or not player.get("active", True):
                        continue
                    try:
                        price = float(player.get("price"))
                    except (TypeError, ValueError):
                        continue
                    if not 1 < price < 1000:
                        continue
                    stamp = player.get("changedAt") or player.get("bookmakerChangedAt") or fallback_stamp
                    if not isinstance(stamp, str) or not stamp.strip():
                        continue
                    quote = {
                        "event_id": f"oddspapi:{fixture_id}",
                        "competition_id": competition_id,
                        "sport": sport,
                        "market": normalized_market,
                        "selection": selection,
                        "odds": price,
                        "provider": PROVIDER,
                        "bookmaker": str(bookmaker).strip().lower(),
                        "point": point,
                        "captured_at": stamp,
                    }
                    book_prices.append(quote)
            if not book_prices:
                continue
            signature = (
                normalized_market, str(point),
                tuple(sorted((row["selection"], row["odds"]) for row in book_prices)),
            )
            # Identical full market prices from two bookmaker slugs are treated
            # as a possible cloned feed and only one is retained.
            if signature in seen_bookmaker_signatures:
                continue
            seen_bookmaker_signatures.add(signature)
            quotes.extend(book_prices)
    return quotes


def sync(*, now=None, request_budget=DEFAULT_REQUEST_BUDGET,
         sports_per_run=DEFAULT_SPORTS_PER_RUN,
         max_odds_requests=DEFAULT_MAX_ODDS_REQUESTS,
         fixtures_per_sport=DEFAULT_FIXTURES_PER_SPORT, fixture_offset=0, client=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(timezone.utc)
    api_key = os.getenv("ODDSPAPI_API_KEY")
    if not api_key:
        return {"provider": PROVIDER, "status": "not_configured", "requests_made": 0}
    report = {
        "provider": PROVIDER, "status": "started", "checked_at": now.isoformat(),
        "sports_selected": [], "fixtures_seen": 0, "events_inserted": 0,
        "quotes_received": 0, "quotes_inserted": 0, "unknown_competitions": 0,
        "odds_requests_made": 0, "requests_made": 0, "request_budget": int(request_budget),
        "odds_requested": False,
        "fixture_offset": max(0, int(fixture_offset)),
        "sport_diagnostics": {},
    }
    own_client = client is None
    client = client or httpx.Client(timeout=45)
    connection = None
    calls_made = 0
    try:
        account = _get(client, "account", {}, api_key)
        calls_made += 1
        report["requests_made"] = calls_made
        subscription = _active_subscription(account)
        if not subscription:
            report.update(status="inactive_subscription", message="No active OddsPapi subscription.")
            report["requests_made"] = calls_made
            Path("oddspapi_sync.json").write_text(json.dumps(report, indent=2, sort_keys=True))
            return report
        limit = int(subscription.get("request_limit") or 0)
        used = int(subscription.get("request_count") or 0)
        remaining = max(0, limit - used - 1)  # reserve this account lookup
        report.update(request_limit=limit, request_count=used, requests_remaining_before_sync=remaining)
        budget = min(int(request_budget), remaining + 1)
        selected = _selected_sports(
            now, limit=sports_per_run,
            secondary_sport=os.getenv("ODDSPAPI_SECONDARY_SPORT"),
        )
        report["sports_selected"] = [
            {"sport_id": sport_id, "sport": sport}
            for sport_id, sport in selected
        ]
        report["sport_diagnostics"] = {
            sport: {
                "sport_id": sport_id,
                "fixtures_returned": 0,
                "fixtures_eligible_mapped": 0,
                "fixtures_rejected_unmapped": 0,
                "odds_lookups": 0,
                "quotes_received": 0,
                "quotes_inserted": 0,
                "status": "not_attempted",
            }
            for sport_id, sport in selected
        }
        minimum_calls = 2 + (2 * len(selected))  # account, catalogue, fixtures + one odds lookup per sport
        report["planned_minimum_requests"] = minimum_calls
        report["available_requests_for_sync"] = budget
        if budget < minimum_calls:
            for sport_report in report["sport_diagnostics"].values():
                sport_report["status"] = "not_attempted_quota_guard"
            report.update(
                status="skipped_quota_guard",
                quota_guard_required_requests=minimum_calls - 1,
                quota_guard_available_requests=remaining,
                quota_guard_total_plan_requests=minimum_calls,
                message=(
                    f"Insufficient additional requests for the planned snapshot "
                    f"({minimum_calls - 1} required after the account check; "
                    f"{remaining} available). No catalogue, fixture, or odds "
                    "requests were made."
                ),
            )
            report["requests_made"] = 1
            Path("oddspapi_sync.json").write_text(json.dumps(report, indent=2, sort_keys=True))
            return report

        markets = _get(client, "markets", {"language": "en"}, api_key)
        calls_made += 1
        report["requests_made"] = calls_made
        market_catalogue = _catalogue_index(markets if isinstance(markets, list) else [])
        report["markets_catalogue_size"] = len(market_catalogue)
        remaining_calls = max(0, budget - 2)  # account + market catalogue
        per_sport_calls = max(0, remaining_calls // len(selected))
        odds_per_sport = min(
            int(fixtures_per_sport),
            max(0, min(int(max_odds_requests), per_sport_calls - 1)),
        )
        if odds_per_sport < 1:
            for sport_report in report["sport_diagnostics"].values():
                sport_report["status"] = "not_attempted_quota_guard"
            report.update(
                status="skipped_quota_guard",
                quota_guard_required_requests=max(0, 1 + len(selected)),
                quota_guard_available_requests=max(0, budget - 2),
                message="Request budget leaves no safe odds lookups; remaining sports were not queried.",
            )
            report["requests_made"] = 2
            Path("oddspapi_sync.json").write_text(json.dumps(report, indent=2, sort_keys=True))
            return report

        connection = connect()
        for sport_id, sport in selected:
            sport_report = {
                "sport_id": sport_id, "fixtures_returned": 0,
                "fixtures_eligible_mapped": 0, "fixtures_rejected_unmapped": 0,
                "odds_lookups": 0, "quotes_received": 0, "quotes_inserted": 0,
                "status": "no_fixtures",
            }
            report["sport_diagnostics"][sport] = sport_report
            # Leave time for ingestion and slip generation before kickoff.
            from_time = now + timedelta(minutes=15)
            to_time = now + timedelta(hours=47, minutes=55)
            calls_made += 1
            report["requests_made"] = calls_made
            fixtures = _get(client, "fixtures", {
                "sportId": sport_id,
                "from": from_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "to": to_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "statusId": 0,
                "hasOdds": "true",
            }, api_key)
            if not isinstance(fixtures, list):
                sport_report["status"] = "invalid_fixture_response"
                continue
            sport_report["fixtures_returned"] = len(fixtures)
            eligible = []
            for fixture in fixtures:
                if not isinstance(fixture, dict) or fixture.get("statusId") != 0 or not fixture.get("hasOdds"):
                    continue
                mapped_sport = sport
                if sport == "rugby":
                    tournament = _norm(fixture.get("tournamentName"))
                    mapped_sport = "rugby_league" if "nrl" in tournament else "rugby_union"
                competition_id = map_competition(
                    mapped_sport, fixture.get("tournamentName", ""), fixture.get("categoryName", "")
                )
                if not competition_id:
                    report["unknown_competitions"] += 1
                    sport_report["fixtures_rejected_unmapped"] += 1
                    continue
                try:
                    start = datetime.fromisoformat(str(fixture.get("startTime")).replace("Z", "+00:00"))
                except ValueError:
                    continue
                if start.tzinfo is None or not now < start.astimezone(timezone.utc) <= to_time:
                    continue
                eligible.append((start, fixture, competition_id, mapped_sport))
            eligible.sort(key=lambda item: item[0])
            report["fixtures_seen"] += len(eligible)
            sport_report["fixtures_eligible_mapped"] = len(eligible)
            sport_report["status"] = "mapped_fixtures_found" if eligible else (
                "unmapped_competitions_only" if sport_report["fixtures_rejected_unmapped"] else "no_eligible_fixtures"
            )
            selected_fixtures = _fixture_window(eligible, fixture_offset, odds_per_sport)
            sport_report["selected_for_odds"] = len(selected_fixtures)
            for _, fixture, competition_id, mapped_sport in selected_fixtures:
                report["odds_requested"] = True
                report["odds_requests_made"] += 1
                sport_report["odds_lookups"] += 1
                calls_made += 1
                report["requests_made"] = calls_made
                odds = _get(client, "odds", {
                    "fixtureId": fixture["fixtureId"], "language": "en", "verbosity": 3,
                }, api_key)
                if not isinstance(odds, dict):
                    continue
                event = {
                    "event_id": f"oddspapi:{fixture['fixtureId']}",
                    "competition_id": competition_id,
                    "sport": mapped_sport,
                    "start_time": fixture["startTime"],
                    "participant_a": odds.get("participant1Name") or fixture.get("participant1Name"),
                    "participant_b": odds.get("participant2Name") or fixture.get("participant2Name"),
                    "provider_tournament_name": fixture.get("tournamentName") or odds.get("tournamentName"),
                    "provider_category_name": fixture.get("categoryName") or odds.get("categoryName"),
                    "status": "scheduled",
                    "provider": PROVIDER,
                    "source_observed_at": now.isoformat(),
                }
                if not event["participant_a"] or not event["participant_b"]:
                    continue
                record_event(connection, event, commit=False)
                quotes = _extract_quotes(odds, market_catalogue, competition_id, mapped_sport)
                report["quotes_received"] += len(quotes)
                sport_report["quotes_received"] += len(quotes)
                for quote in quotes:
                    result = record_market_quote(connection, quote, commit=False)
                    inserted = int(result["inserted"])
                    report["quotes_inserted"] += inserted
                    sport_report["quotes_inserted"] += inserted
                if quotes:
                    sport_report["status"] = "quotes_ingested"
                elif sport_report["status"] == "mapped_fixtures_found":
                    sport_report["status"] = "odds_returned_no_supported_quotes"
                report["events_inserted"] += 1
        connection.commit()
        report.update(status="completed", message="OddsPapi fixtures and active bookmaker markets ingested.")
    except (httpx.HTTPError, RuntimeError, ValueError, KeyError) as exc:
        if connection is not None:
            connection.rollback()
        report.update(status="provider_error", error=str(exc))
    finally:
        if connection is not None:
            connection.close()
        if own_client:
            client.close()
    report["requests_made"] = calls_made
    Path("oddspapi_sync.json").write_text(json.dumps(report, indent=2, sort_keys=True))
    return report


if __name__ == "__main__":
    result = sync(
        request_budget=int(os.getenv("ODDSPAPI_REQUEST_BUDGET", DEFAULT_REQUEST_BUDGET)),
        max_odds_requests=int(os.getenv("ODDSPAPI_MAX_ODDS_REQUESTS", DEFAULT_MAX_ODDS_REQUESTS)),
        sports_per_run=int(os.getenv("ODDSPAPI_SPORTS_PER_RUN", DEFAULT_SPORTS_PER_RUN)),
        fixtures_per_sport=int(os.getenv("ODDSPAPI_FIXTURES_PER_SPORT", DEFAULT_FIXTURES_PER_SPORT)),
        fixture_offset=int(os.getenv("ODDSPAPI_FIXTURE_OFFSET", "0")),
    )
    print("OddsPapi sync status:", result.get("status"))
    print("Sports selected:", len(result.get("sports_selected", [])))
    print("Events inserted:", result.get("events_inserted", 0))
    print("Quotes inserted:", result.get("quotes_inserted", 0))
    print("API requests made:", result.get("requests_made", 0))
    if result.get("status") == "skipped_quota_guard":
        print(
            "Quota guard:",
            result.get("quota_guard_available_requests", 0),
            "additional requests available /",
            result.get("quota_guard_required_requests", 0),
            "additional requests required",
        )
    for sport, diagnostic in result.get("sport_diagnostics", {}).items():
        print(
            f"Sport diagnostic [{sport}]: {diagnostic.get('status')}; "
            f"fixtures={diagnostic.get('fixtures_returned', 0)}; "
            f"mapped={diagnostic.get('fixtures_eligible_mapped', 0)}; "
            f"unmapped={diagnostic.get('fixtures_rejected_unmapped', 0)}; "
            f"odds_lookups={diagnostic.get('odds_lookups', 0)}; "
            f"quotes={diagnostic.get('quotes_received', 0)}"
        )
    if result.get("status") not in {"completed", "not_configured", "skipped_quota_guard"}:
        raise SystemExit(1)
