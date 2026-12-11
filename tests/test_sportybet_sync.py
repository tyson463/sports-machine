from datetime import datetime, timedelta, timezone
import sportybet_sync as sync
from event_identity import canonical_event_id

def _payload(now):
    start = int((now + timedelta(hours=5)).timestamp() * 1000)
    return {"data": {"tournaments": [{"name": "Premier League", "categoryName": "England",
        "id": "sr:tournament:17", "events": [{"eventId": "sr:match:123",
        "homeTeamName": "Alpha FC", "awayTeamName": "Beta FC", "estimateStartTime": start,
        "markets": [{"id": "1", "desc": "1X2", "status": "0", "outcomes": [
            {"id": "1", "desc": "Home", "odds": "2.10", "isActive": True},
            {"id": "2", "desc": "Draw", "odds": "3.20", "isActive": True},
            {"id": "3", "desc": "Away", "odds": "3.50", "isActive": True}]}]}]}]}}

def test_normalize_sportybet_premier_league_fixture_and_quotes():
    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    result = sync.normalize_payload(_payload(now), now=now)
    assert len(result["events"]) == 1
    assert result["events"][0]["competition_id"] == "eng_premier_league"
    assert result["events"][0]["event_id"] == canonical_event_id(
        "football", "eng_premier_league", "Alpha FC", "Beta FC",
        (now + timedelta(hours=5)).isoformat(),
    )
    assert len(result["quotes"]) == 3
    assert {q["selection"] for q in result["quotes"]} == {"Alpha FC", "Draw", "Beta FC"}
    assert all(q["bookmaker"] == "SportyBet Kenya" for q in result["quotes"])

def test_unknown_tournament_is_not_guessed():
    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    payload = _payload(now)
    payload["data"]["tournaments"][0]["categoryName"] = "Unknown Country"
    result = sync.normalize_payload(payload, now=now)
    assert result["events"] == [] and result["quotes"] == []
    assert result["unmapped_events"] == 1

def test_far_future_events_are_excluded():
    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    payload = _payload(now)
    payload["data"]["tournaments"][0]["events"][0]["estimateStartTime"] = int((now + timedelta(days=5)).timestamp() * 1000)
    result = sync.normalize_payload(payload, now=now)
    assert result["events"] == [] and result["quotes"] == []


def test_normalizes_available_goals_and_btts_markets():
    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    payload = _payload(now)
    markets = payload["data"]["tournaments"][0]["events"][0]["markets"]
    markets.extend([
        {"id": "18", "desc": "Over/Under", "specifier": "total=2.5", "status": "0", "outcomes": [
            {"desc": "Over 2.5", "odds": "1.85", "isActive": True},
            {"desc": "Under 2.5", "odds": "1.95", "isActive": True},
        ]},
        {"id": "29", "desc": "GG/NG", "status": "0", "outcomes": [
            {"desc": "GG", "odds": "1.75", "isActive": True},
            {"desc": "NG", "odds": "2.05", "isActive": True},
        ]},
        {"id": "10", "desc": "Double Chance", "status": "0", "outcomes": [
            {"desc": "1X", "odds": "1.30", "isActive": True},
            {"desc": "12", "odds": "4.50", "isActive": True},
            {"desc": "X2", "odds": "5.00", "isActive": True},
        ]},
    ])
    result = sync.normalize_payload(payload, now=now)
    goals = [q for q in result["quotes"] if q["market"] == "totals"]
    btts = [q for q in result["quotes"] if q["market"] == "both_teams_to_score"]
    double_chance = [q for q in result["quotes"] if q["market"] == "double_chance"]
    assert {(q["selection"], q["point"]) for q in goals} == {("Over", 2.5), ("Under", 2.5)}
    assert {q["selection"] for q in btts} == {"Yes", "No"}
    assert {q["selection"] for q in double_chance} == {"1X", "12", "X2"}
    assert len(result["events"]) == 1


def test_ignores_unrecognized_sportybet_markets():
    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    payload = _payload(now)
    payload["data"]["tournaments"][0]["events"][0]["markets"].append({
        "id": "unknown", "desc": "Correct Score", "status": "0",
        "outcomes": [{"desc": "2-1", "odds": "8.0", "isActive": True}],
    })
    result = sync.normalize_payload(payload, now=now)
    assert {q["market"] for q in result["quotes"]} == {"1x2"}


def test_market_kind_accepts_only_full_time_main_markets():
    assert sync._market_kind({"desc": "1X2 | Full Time"}) == "1x2"
    assert sync._market_kind({"id": "18", "desc": "Over/Under"}) == "totals"
    assert sync._market_kind({"desc": "Over/Under | Full Time"}) == "totals"
    assert sync._market_kind({"id": "29", "desc": "GG/NG"}) == "both_teams_to_score"
    assert sync._market_kind({"id": "10", "desc": "Double Chance"}) == "double_chance"


def test_market_kind_rejects_intervals_combined_and_non_goal_totals():
    assert sync._market_kind({"desc": "1X2 Intervals"}) is None
    assert sync._market_kind({"desc": "1X2 and Both Teams To Score | Full Time"}) is None
    assert sync._market_kind({"desc": "Total Bookings Over/Under | Full Time"}) is None
    assert sync._market_kind({"desc": "Total Corners Over/Under | Full Time"}) is None
    assert sync._market_kind({"desc": "Over/Under | {home} | Full Time"}) is None
