from datetime import datetime, timedelta, timezone
import json

import generate_multi_market_slips as generator
import ingest_kenya_batch_local as local_ingest
from sports_market_store import connect, initialize, record_event, record_market_quote, list_market_quotes


def _event(event_id, now, home, away):
    return {
        "event_id": event_id,
        "competition_id": "eng_premier_league",
        "sport": "football",
        "start_time": (now + timedelta(hours=24)).isoformat(),
        "participant_a": home,
        "participant_b": away,
        "status": "scheduled",
        "provider": "sportybet",
        "source_observed_at": now.isoformat(),
        "provider_tournament_name": "Premier League",
        "provider_category_name": "England",
    }


def test_local_batch_ingestion_persists_events_and_quotes(tmp_path, monkeypatch):
    now = datetime(2026, 12, 11, 10, tzinfo=timezone.utc)
    event = _event("local-event", now, "Alpha", "Beta")
    quote = {
        "event_id": "local-event",
        "competition_id": "eng_premier_league",
        "sport": "football",
        "market": "totals",
        "selection": "Over",
        "point": 2.5,
        "odds": 1.45,
        "provider": "sportybet",
        "bookmaker": "SportyBet Kenya",
        "captured_at": now.isoformat(),
    }
    batch_path = tmp_path / "batch.json"
    batch_path.write_text(json.dumps({"events": [event], "quotes": [quote]}))
    database_path = tmp_path / "market-store.sqlite3"
    monkeypatch.setattr(local_ingest, "connect", lambda: connect(str(database_path)))

    report = local_ingest.ingest_batch(batch_path)

    assert report["status"] == "ingested"
    assert report["events_received"] == 1
    assert report["quotes_received"] == 1
    assert report["markets"] == ["totals"]
    connection = connect(str(database_path))
    assert len(list_market_quotes(connection, "local-event", market="totals")) == 1
    connection.close()


def test_local_generator_can_choose_goal_market_over_straight_win(tmp_path, monkeypatch):
    now = datetime.now(timezone.utc)
    connection = connect(":memory:")
    initialize(connection)
    teams = [("Alpha", "Beta"), ("Gamma", "Delta"), ("Epsilon", "Zeta")]
    for index, (home, away) in enumerate(teams):
        event_id = f"event-{index}"
        for provider in ("sportybet", "betpawa"):
            record_event(connection, {
                **_event(event_id, now, home, away),
                "provider": provider,
            }, commit=False)
        for bookmaker, provider in (
            ("SportyBet Kenya", "sportybet"),
            ("BetPawa Kenya", "betpawa"),
        ):
            for selection, odds in ((home, 1.40), ("Draw", 5.50), (away, 5.00)):
                record_market_quote(connection, {
                    "event_id": event_id,
                    "competition_id": "eng_premier_league",
                    "sport": "football",
                    "market": "1x2",
                    "selection": selection,
                    "point": None,
                    "odds": odds,
                    "provider": provider,
                    "bookmaker": bookmaker,
                    "captured_at": now.isoformat(),
                }, commit=False)
            for selection, odds in (("Over", 1.40), ("Under", 3.20)):
                record_market_quote(connection, {
                    "event_id": event_id,
                    "competition_id": "eng_premier_league",
                    "sport": "football",
                    "market": "totals",
                    "selection": selection,
                    "point": 2.5,
                    "odds": odds,
                    "provider": provider,
                    "bookmaker": bookmaker,
                    "captured_at": now.isoformat(),
                }, commit=False)
    connection.commit()
    monkeypatch.setattr(generator, "connect", lambda: connection)
    monkeypatch.setenv("FOOTBALL_SLIP_OUTPUT", str(tmp_path / "football.json"))
    # The builder now caps exposure at two legs per competition.
    monkeypatch.setenv("FOOTBALL_SLIP_MIN_ODDS", "1.9")
    monkeypatch.setenv("FOOTBALL_SLIP_MAX_ODDS", "2.1")

    result = generator.generate()

    assert result["eligible_slip_count"] == 1
    assert result["slips"][0]["leg_count"] == 2
    assert {leg["market"] for leg in result["slips"][0]["legs"]} == {"totals"}
    assert {leg["selection"] for leg in result["slips"][0]["legs"]} == {"Over"}
    assert (tmp_path / "football.json").exists()
    connection.close()
