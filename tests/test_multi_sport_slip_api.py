from datetime import datetime, timezone

import main
from sports_market_store import connect


def test_multi_sport_endpoint_defaults_to_all_registered_sports(monkeypatch):
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(":memory:"))
    result = main.build_automatic_multi_sport_slip_proposals()
    assert result["sports_considered"] == 14
    assert result["status"] == "no_qualifying_slips"
    assert result["automated_bet_placement"] is False
    assert result["approval_required"] is True


def test_multi_sport_endpoint_can_filter_sports(monkeypatch):
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(":memory:"))
    result = main.build_automatic_multi_sport_slip_proposals(sports="basketball,tennis")
    assert result["sports_considered"] == 2
    assert set(result["sport_coverage"]) == {"basketball", "tennis"}


def test_multi_sport_endpoint_archives_generated_snapshot(monkeypatch, tmp_path):
    database_path = tmp_path / "api-slip-history.sqlite3"
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(database_path))
    result = main.build_automatic_multi_sport_slip_proposals()
    assert result["archive"]["saved"] is True
    assert result["archive"]["new_snapshot"] is True
    history = main.get_multi_sport_slip_history()
    assert history["count"] == 1
    assert history["snapshots"][0]["snapshot_id"] == result["archive"]["snapshot_id"]
    assert "payload" not in history["snapshots"][0]



def test_public_slip_endpoint_returns_only_small_preview(monkeypatch, tmp_path):
    database_path = tmp_path / "preview.sqlite3"
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(database_path))
    full_result = {
        "generated_at": "2026-12-09T12:00:00+00:00",
        "status": "proposed",
        "eligible_slip_count": 4,
        "candidate_count": 9,
        "slips": [{"slip_number": i} for i in range(4)],
        "candidate_pool": [{"candidate": i} for i in range(9)],
        "filters": {},
    }
    monkeypatch.setattr(main, "build_multi_sport_slips", lambda *args, **kwargs: full_result)
    preview = main.build_automatic_multi_sport_slip_proposals()
    assert len(preview["slips"]) == 1
    assert len(preview["candidate_pool"]) == 3
    assert preview["eligible_slip_count"] == 1
    assert preview["total_eligible_slip_count"] == 4
    assert preview["premium_access_required_for_full_feed"] is True

    snapshot = main.get_multi_sport_slip_snapshot(preview["archive"]["snapshot_id"])
    assert len(snapshot["payload"]["slips"]) == 1
    assert len(snapshot["payload"]["candidate_pool"]) == 3


def test_authenticated_premium_builder_can_return_full_feed(monkeypatch, tmp_path):
    database_path = tmp_path / "premium-full-feed.sqlite3"
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connect(database_path))
    full_result = {
        "generated_at": "2026-12-09T12:00:00+00:00",
        "status": "proposed",
        "eligible_slip_count": 4,
        "candidate_count": 9,
        "slips": [{"slip_number": i} for i in range(4)],
        "candidate_pool": [{"candidate": i} for i in range(9)],
        "filters": {},
    }
    monkeypatch.setattr(main, "build_multi_sport_slips", lambda *args, **kwargs: full_result)
    result = main.build_automatic_multi_sport_slip_proposals(preview=False)
    assert len(result["slips"]) == 4
    assert len(result["candidate_pool"]) == 9
    assert result["eligible_slip_count"] == 4
    assert result["candidate_count"] == 9
    assert result["preview"] is False
    assert result["premium_access_required_for_full_feed"] is False
