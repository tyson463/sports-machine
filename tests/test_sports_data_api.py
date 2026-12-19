from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

import main
from main import app
from sports_market_store import connect, record_event, record_market_quote

client = TestClient(app)


def _seed_database(path):
    connection = connect(path)
    record_event(connection, {
        "event_id": "nba-api-1",
        "competition_id": "nba",
        "sport": "basketball",
        "start_time": "2026-12-09T19:00:00Z",
        "home_or_player_a": "Boston",
        "away_or_player_b": "New York",
        "status": "scheduled",
        "provider": "test-feed",
        "source_observed_at": "2026-12-08T16:00:00Z",
    })
    record_market_quote(connection, {
        "event_id": "nba-api-1",
        "competition_id": "nba",
        "sport": "basketball",
        "market": "moneyline",
        "selection": "Boston",
        "odds": 1.8,
        "provider": "test-feed",
        "captured_at": "2026-12-08T16:01:00Z",
    })
    return connection


def test_sports_data_read_apis_expose_observations_and_storage_health(tmp_path, monkeypatch):
    path = tmp_path / "api-sports.sqlite3"
    seed = _seed_database(path)
    seed.close()
    monkeypatch.setattr(
        main, "connect_sports_market_db", lambda: connect(path)
    )

    observations = client.get(
        "/sports/data/events/nba-api-1/observations"
    )
    quotes = client.get("/sports/data/events/nba-api-1/quotes?market=moneyline")
    health = client.get("/sports/data/health")

    assert observations.status_code == 200
    assert observations.json()[0]["event_id"] == "nba-api-1"
    assert quotes.status_code == 200
    assert quotes.json()[0]["odds"] == 1.8
    assert health.status_code == 200
    assert health.json()["event_observations"] == 1
    assert health.json()["market_quotes"] == 1
    assert health.json()["competitions_with_events"] == 1


def test_sports_data_read_apis_validate_limits(tmp_path, monkeypatch):
    monkeypatch.setattr(
        main, "connect_sports_market_db", lambda: connect(tmp_path / "limits.sqlite3")
    )
    response = client.get(
        "/sports/data/events/nba-api-1/observations?limit=0"
    )
    assert response.status_code == 422


def test_provider_coverage_distinguishes_observed_odds_from_unconnected_leagues(tmp_path, monkeypatch):
    path = tmp_path / "coverage.sqlite3"
    seed = _seed_database(path)
    seed.close()
    monkeypatch.setattr(
        main, "connect_sports_market_db", lambda: connect(path)
    )

    response = client.get("/sports/data/coverage")
    assert response.status_code == 200
    coverage = {row["competition_id"]: row for row in response.json()}
    assert coverage["nba"]["provider_data_status"] == "ODDS_AVAILABLE"
    assert coverage["nba"]["bookmakers_observed"] == 0
    assert coverage["eng_premier_league"]["provider_data_status"] == "NOT_CONNECTED"
    assert coverage["nba"]["model_validation"] == "not_tested"


def test_market_movement_api_compares_same_bookmaker_and_line(tmp_path, monkeypatch):
    path = tmp_path / "movement.sqlite3"
    connection = connect(path)
    for odds, captured_at in [
        (1.95, "2026-12-08T15:00:00Z"),
        (1.85, "2026-12-08T16:00:00Z"),
    ]:
        record_market_quote(connection, {
            "event_id": "movement-event",
            "competition_id": "nba",
            "sport": "basketball",
            "market": "spread",
            "selection": "Boston",
            "odds": odds,
            "provider": "test-feed",
            "bookmaker": "book-a",
            "point": -3.5,
            "captured_at": captured_at,
        })
    connection.close()
    monkeypatch.setattr(
        main, "connect_sports_market_db", lambda: connect(path)
    )

    response = client.get(
        "/sports/data/events/movement-event/movement?market=spread&bookmaker=book-a&point=-3.5"
    )
    assert response.status_code == 200
    movement = response.json()[0]
    assert movement["direction"] == "SHORTENING"
    assert movement["observation_count"] == 2
    assert movement["bookmaker"] == "book-a"
    assert movement["point"] == "-3.5"


def _seed_market_intelligence_event(path, *, stale=False):
    now = datetime.now(timezone.utc)
    captured = now - timedelta(minutes=20 if stale else 1)
    connection = connect(path)
    record_event(connection, {
        "event_id": "intel-api-1",
        "competition_id": "eng_premier_league",
        "sport": "football",
        "start_time": (now + timedelta(hours=24)).isoformat(),
        "participant_a": "Arsenal",
        "participant_b": "Liverpool",
        "status": "scheduled",
        "provider": "test-feed",
        "source_observed_at": now.isoformat(),
    })
    prices = {
        "Book A": {"Arsenal": 2.0, "Draw": 3.5, "Liverpool": 4.0},
        "Book B": {"Arsenal": 1.95, "Draw": 3.6, "Liverpool": 4.1},
        "Book C": {"Arsenal": 2.1, "Draw": 3.4, "Liverpool": 3.9},
    }
    for bookmaker, outcomes in prices.items():
        for selection, odds in outcomes.items():
            record_market_quote(connection, {
                "event_id": "intel-api-1",
                "competition_id": "eng_premier_league",
                "sport": "football",
                "market": "1x2",
                "selection": selection,
                "odds": odds,
                "provider": bookmaker.casefold().replace(" ", "_"),
                "bookmaker": bookmaker,
                "captured_at": captured.isoformat(),
            })
    connection.close()


def test_event_market_intelligence_detail_and_upcoming_list(tmp_path, monkeypatch):
    path = tmp_path / "market-intelligence.sqlite3"
    _seed_market_intelligence_event(path)
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(path))

    detail = client.get("/sports/intelligence/events/intel-api-1")
    listing = client.get(
        "/sports/intelligence/events",
        params={"sport": "football", "horizon_hours": 48, "limit": 10},
    )

    assert detail.status_code == 200
    assert detail.json()["event"]["event_id"] == "intel-api-1"
    assert detail.json()["event"]["latest_observation_provider"] == "test-feed"
    assert detail.json()["markets"][0]["complete_bookmaker_count"] == 3
    assert "book_a" in detail.json()["markets"][0]["providers"]
    assert detail.json()["prediction"]["status"] == "unavailable_unvalidated"
    assert listing.status_code == 200
    assert listing.json()["total_events"] == 1
    assert listing.json()["events"][0]["event"]["event_id"] == "intel-api-1"


def test_event_market_intelligence_excludes_stale_prices(tmp_path, monkeypatch):
    path = tmp_path / "market-intelligence-stale.sqlite3"
    _seed_market_intelligence_event(path, stale=True)
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(path))

    response = client.get("/sports/intelligence/events/intel-api-1")
    assert response.status_code == 200
    assert response.json()["analysis_status"] == "insufficient_fresh_market_data"
    assert response.json()["data_quality"]["stale_quote_count"] == 9
    assert response.json()["markets"] == []


def test_event_market_intelligence_rejects_invalid_filters():
    assert client.get("/sports/intelligence/events?sport=not-a-sport").status_code == 422
    assert client.get(
        "/sports/intelligence/events",
        params={"sport": "basketball", "competition_id": "eng_premier_league"},
    ).status_code == 422
    assert client.get(
        "/sports/intelligence/events?max_quote_age_minutes=0"
    ).status_code == 422


def test_intelligence_event_list_balances_sports_before_applying_limit(tmp_path, monkeypatch):
    path = tmp_path / "balanced-intelligence.sqlite3"
    now = datetime.now(timezone.utc)
    connection = connect(path)
    events = [
        ("football", "eng_premier_league", "Football A", "Football B", 1),
        ("football", "eng_premier_league", "Football C", "Football D", 2),
        ("football", "eng_premier_league", "Football E", "Football F", 3),
        ("football", "eng_premier_league", "Football G", "Football H", 4),
        ("basketball", "nba", "Basketball A", "Basketball B", 5),
        ("basketball", "nba", "Basketball C", "Basketball D", 6),
    ]
    for index, (sport, competition, home, away, hours) in enumerate(events):
        record_event(connection, {
            "event_id": f"balanced-intel-{index}",
            "competition_id": competition,
            "sport": sport,
            "start_time": (now + timedelta(hours=hours)).isoformat(),
            "participant_a": home,
            "participant_b": away,
            "status": "scheduled",
            "provider": "test-feed",
            "source_observed_at": now.isoformat(),
        })
    connection.close()
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(path))

    response = client.get(
        "/sports/intelligence/events",
        params={"horizon_hours": 24, "limit": 4},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total_events"] == 6
    assert data["returned_events"] == 4
    assert data["filters"]["sort_policy"] == "round_robin_by_sport_then_kickoff"
    sports = [event["event"]["sport"] for event in data["events"]]
    assert sports.count("football") == 2
    assert sports.count("basketball") == 2

    first_as_of = data["generated_at"]
    second_page = client.get(
        "/sports/intelligence/events",
        params={"horizon_hours": 24, "limit": 4, "offset": 4, "as_of": first_as_of},
    )
    assert second_page.status_code == 200
    assert second_page.json()["total_events"] == 6
    assert second_page.json()["filters"]["as_of"] == first_as_of
    assert second_page.json()["returned_events"] == 2
    assert second_page.json()["next_offset"] is None
    assert [event["event"]["event_id"] for event in second_page.json()["events"]] == [
        "balanced-intel-2", "balanced-intel-3"
    ]


def test_event_intelligence_rejects_invalid_offsets():
    assert client.get("/sports/intelligence/events?offset=-1").status_code == 422
    assert client.get("/sports/intelligence/events?offset=2001").status_code == 422


def test_event_intelligence_rejects_naive_or_invalid_as_of_timestamps():
    assert client.get("/sports/intelligence/events?as_of=not-a-date").status_code == 422
    assert client.get("/sports/intelligence/events?as_of=2026-12-19T10:00:00").status_code == 422


def _api_result(event_id="nba-api-1"):
    return {
        "event_id": event_id,
        "competition_id": "nba",
        "sport": "basketball",
        "provider": "espn",
        "provider_event_id": "espn-api-result-1",
        "start_time": "2026-12-09T19:00:00Z",
        "participant_a": "Boston",
        "participant_b": "New York",
        "score_a": 108,
        "score_b": 101,
        "outcome": "a",
        "match_method": "canonical_event_id",
        "observed_at": "2026-12-10T02:00:00Z",
        "source_url": "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard",
    }


def test_result_ingestion_requires_auth_and_known_event(tmp_path, monkeypatch):
    path = tmp_path / "result-ingest.sqlite3"
    seed = _seed_database(path)
    seed.close()
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(path))
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "result-secret")

    payload = {"results": [_api_result()]}
    assert client.post("/sports/data/ingest/results", json=payload).status_code == 401
    assert client.post(
        "/sports/data/ingest/results", json=payload,
        headers={"Authorization": "Bearer wrong"},
    ).status_code == 401

    response = client.post(
        "/sports/data/ingest/results", json=payload,
        headers={"Authorization": "Bearer result-secret"},
    )
    assert response.status_code == 200
    assert response.json()["inserted"] == 1
    replay = client.post(
        "/sports/data/ingest/results", json=payload,
        headers={"Authorization": "Bearer result-secret"},
    )
    assert replay.status_code == 200
    assert replay.json()["replayed"] == 1

    unknown = client.post(
        "/sports/data/ingest/results",
        json={"results": [_api_result("unknown-event")]},
        headers={"Authorization": "Bearer result-secret"},
    )
    assert unknown.status_code == 422
    assert client.get("/sports/data/results/coverage").json()["event_count"] == 1
    detail = client.get("/sports/data/results/nba-api-1")
    assert detail.status_code == 200
    assert detail.json()["results"][0]["score_a"] == 108


def test_result_candidate_api_returns_recent_completed_fixture_candidates(tmp_path, monkeypatch):
    path = tmp_path / "result-candidates.sqlite3"
    connection = connect(path)
    now = datetime.now(timezone.utc)
    start = (now - timedelta(hours=2)).isoformat()
    record_event(connection, {
        "event_id": "recent-score-candidate",
        "competition_id": "nba",
        "sport": "basketball",
        "start_time": start,
        "participant_a": "Boston",
        "participant_b": "New York",
        "status": "scheduled",
        "provider": "moviodds",
        "source_observed_at": (now - timedelta(hours=3)).isoformat(),
    })
    connection.close()
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(path))
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "candidate-secret")

    assert client.get("/sports/data/results/candidates").status_code == 401
    response = client.get(
        "/sports/data/results/candidates?days_back=3&limit=100",
        headers={"Authorization": "Bearer candidate-secret"},
    )
    assert response.status_code == 200
    assert response.json()["total_events"] == 1
    assert response.json()["events"][0]["event_id"] == "recent-score-candidate"
    seven_day_response = client.get(
        "/sports/data/results/candidates?days_back=7&limit=5000",
        headers={"Authorization": "Bearer candidate-secret"},
    )
    assert seven_day_response.status_code == 200
    assert seven_day_response.json()["total_events"] == 1
    assert client.get(
        "/sports/data/results/candidates?days_back=8",
        headers={"Authorization": "Bearer candidate-secret"},
    ).status_code == 422
