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


def test_multi_sport_endpoint_archives_generated_snapshot(monkeypatch):
    connection = connect(":memory:")
    monkeypatch.setattr(main, "connect_sports_market_db", lambda: connection)
    result = main.build_automatic_multi_sport_slip_proposals()
    assert result["archive"]["saved"] is True
    assert result["archive"]["new_snapshot"] is True
    history = main.get_multi_sport_slip_history()
    assert history["count"] == 1
    assert history["snapshots"][0]["snapshot_id"] == result["archive"]["snapshot_id"]
    connection.close()
