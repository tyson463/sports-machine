from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import json

from daily_slip_queue import prepare_daily_queue, mark_queue_item


def _slip(offset=0, leg_count=3):
    kickoff = datetime(2026, 12, 10, 15 + offset, 0, tzinfo=ZoneInfo("Africa/Nairobi")).astimezone(timezone.utc)
    legs = []
    fixtures = [
        ("Alpha FC", "Beta FC"),
        ("Gamma FC", "Delta FC"),
        ("Epsilon FC", "Zeta FC"),
    ]
    for index, (home, away) in enumerate(fixtures[:leg_count]):
        legs.append({
            "event_id": f"event-{offset}-{index}",
            "sport": "football",
            "sport_name": "Football",
            "competition_id": "league-1",
            "competition": "League One",
            "participant_a": home,
            "participant_b": away,
            "kickoff": kickoff.isoformat(),
            "market": "1x2",
            "selection": "Home",
            "odds": 1.5,
            "model_price_edge": 0.03,
            "model_validation_status": "validated",
            "probability_source": "independent_model",
        })
    return {"leg_count": len(legs), "slip_number": offset + 1, "legs": legs}


def _write(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


def test_daily_queue_incrementally_adds_new_proposals_and_preserves_pending_items(tmp_path, monkeypatch):
    import daily_slip_queue
    monkeypatch.setattr(daily_slip_queue, "_now", lambda: datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc))
    source = tmp_path / "source.json"
    queue = tmp_path / "daily_slip_queue.json"
    ledger = tmp_path / "telegram_published_slips.json"
    _write(source, {"generated_at": "first-run", "slips": [_slip(0), _slip(1)]})

    first = prepare_daily_queue(source, queue, ledger)
    assert len(first["items"]) == 2
    assert all(item["status"] == "pending" for item in first["items"])

    _write(source, {"generated_at": "second-run", "slips": [_slip(2)]})
    second = prepare_daily_queue(source, queue, ledger)
    assert len(second["items"]) == 3
    assert second["generated_at"] == "first-run"
    assert second["last_source_generated_at"] == "second-run"
    assert second["last_run_added_count"] == 1


def test_daily_queue_reconciles_sent_and_ambiguous_telegram_receipts(tmp_path, monkeypatch):
    import daily_slip_queue
    monkeypatch.setattr(daily_slip_queue, "_now", lambda: datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc))
    source = tmp_path / "source.json"
    queue = tmp_path / "daily_slip_queue.json"
    ledger = tmp_path / "telegram_published_slips.json"
    _write(source, {"generated_at": "test", "slips": [_slip(0), _slip(1)]})
    state = prepare_daily_queue(source, queue, ledger)
    first, second = state["items"]

    mark_queue_item(queue, first["fingerprint"], "sent", message_id=123)
    _write(ledger, {"version": 1, "published": [{
        "fingerprint": second["fingerprint"],
        "delivery_state": "unknown",
    }]})

    refreshed = prepare_daily_queue(source, queue, ledger)
    statuses = {item["fingerprint"]: item["status"] for item in refreshed["items"]}
    assert statuses[first["fingerprint"]] == "sent"
    assert statuses[second["fingerprint"]] == "unknown"


def test_daily_queue_accepts_valid_slips_across_nairobi_dates(tmp_path, monkeypatch):
    import daily_slip_queue
    monkeypatch.setattr(daily_slip_queue, "_now", lambda: datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc))
    source = tmp_path / "source.json"
    queue = tmp_path / "daily_slip_queue.json"
    ledger = tmp_path / "telegram_published_slips.json"
    slip = _slip(0)
    tomorrow = datetime(2026, 12, 11, 15, 0, tzinfo=ZoneInfo("Africa/Nairobi")).astimezone(timezone.utc).isoformat()
    for leg in slip["legs"]:
        leg["kickoff"] = tomorrow
    _write(source, {"generated_at": "test", "slips": [slip]})

    state = prepare_daily_queue(source, queue, ledger)
    assert len(state["items"]) == 1
    assert state["items"][0]["status"] == "pending"
    assert state["queue_rejected_count"] == 0


def test_daily_queue_does_not_readd_slips_already_in_publication_ledger(tmp_path, monkeypatch):
    import daily_slip_queue
    monkeypatch.setattr(daily_slip_queue, "_now", lambda: datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc))
    source = tmp_path / "source.json"
    queue = tmp_path / "daily_slip_queue.json"
    ledger = tmp_path / "telegram_published_slips.json"
    slip = _slip(0)
    from daily_slip_queue import _fingerprint
    _write(source, {"generated_at": "fresh", "slips": [slip]})
    _write(ledger, {"version": 1, "published": [{
        "fingerprint": _fingerprint(slip), "delivery_state": "sent",
    }]})
    state = prepare_daily_queue(source, queue, ledger)
    assert state["items"] == []


def test_daily_queue_carries_pending_future_slips_across_midnight(tmp_path, monkeypatch):
    import daily_slip_queue
    source = tmp_path / "source.json"
    queue = tmp_path / "daily_slip_queue.json"
    ledger = tmp_path / "telegram_published_slips.json"
    monkeypatch.setattr(daily_slip_queue, "_now", lambda: datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc))
    slip = _slip(0)
    tomorrow = datetime(2026, 12, 11, 15, 0, tzinfo=ZoneInfo("Africa/Nairobi")).astimezone(timezone.utc).isoformat()
    for leg in slip["legs"]:
        leg["kickoff"] = tomorrow
    _write(source, {"generated_at": "first", "slips": [slip]})
    first = prepare_daily_queue(source, queue, ledger)
    fingerprint = first["items"][0]["fingerprint"]
    monkeypatch.setattr(daily_slip_queue, "_now", lambda: datetime(2026, 12, 10, 22, 0, tzinfo=timezone.utc))
    next_day = prepare_daily_queue(source, queue, ledger)
    assert next_day["active_date"] == "2026-12-11"
    assert len(next_day["items"]) == 1
    assert next_day["items"][0]["fingerprint"] == fingerprint
    assert next_day["items"][0]["status"] == "pending"


def test_daily_queue_accepts_two_leg_slips_and_rejects_single_legs(tmp_path, monkeypatch):
    import daily_slip_queue
    monkeypatch.setattr(daily_slip_queue, "_now", lambda: datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc))
    source = tmp_path / "source.json"
    queue = tmp_path / "daily_slip_queue.json"
    ledger = tmp_path / "telegram_published_slips.json"
    two_leg = _slip(0, leg_count=2)
    one_leg = _slip(1, leg_count=1)
    _write(source, {"generated_at": "two-leg-run", "slips": [two_leg, one_leg]})

    state = prepare_daily_queue(source, queue, ledger)

    assert len(state["items"]) == 1
    assert state["items"][0]["slip"]["leg_count"] == 2
    assert state["queue_rejected_count"] == 1



def test_daily_queue_expires_pending_slips_when_model_edge_gate_fails(tmp_path, monkeypatch):
    import daily_slip_queue
    monkeypatch.setattr(daily_slip_queue, "_now", lambda: datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc))
    source = tmp_path / "source.json"
    queue = tmp_path / "daily_slip_queue.json"
    ledger = tmp_path / "telegram_published_slips.json"
    invalid = _slip(0)
    invalid["legs"][0]["model_price_edge"] = -0.24
    _write(queue, {
        "version": 1, "timezone": "Africa/Nairobi", "active_date": "2026-12-10",
        "generated_at": "old", "last_source_generated_at": "same",
        "items": [{"fingerprint": "old-invalid", "status": "pending", "slip": invalid}],
        "history": [],
    })
    _write(source, {"generated_at": "same", "slips": []})

    state = prepare_daily_queue(source, queue, ledger)

    assert state["items"][0]["status"] == "not_bet_eligible"
    assert state["items"][0]["reason"] == "independent_model_edge_or_validation_gate_failed"
    assert state["items"][0]["slip"] == invalid


def test_daily_queue_expires_pending_slips_after_kickoff(tmp_path, monkeypatch):
    import daily_slip_queue
    now = datetime(2026, 12, 10, 14, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(daily_slip_queue, "_now", lambda: now)
    source = tmp_path / "source.json"
    queue = tmp_path / "daily_slip_queue.json"
    ledger = tmp_path / "telegram_published_slips.json"
    expired = _slip(0)
    for leg in expired["legs"]:
        leg["kickoff"] = (now - timedelta(minutes=10)).isoformat()
    _write(queue, {
        "version": 1, "timezone": "Africa/Nairobi", "active_date": "2026-12-10",
        "generated_at": "old", "last_source_generated_at": "same",
        "items": [{"fingerprint": "old-expired", "status": "pending", "slip": expired}],
        "history": [],
    })
    _write(source, {"generated_at": "same", "slips": []})

    state = prepare_daily_queue(source, queue, ledger)

    assert state["items"][0]["status"] == "expired"
    assert state["items"][0]["reason"] == "kickoff_expired_or_outside_queue_horizon"


def test_daily_queue_rejects_new_slips_below_model_edge_threshold(tmp_path, monkeypatch):
    import daily_slip_queue
    monkeypatch.setattr(daily_slip_queue, "_now", lambda: datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc))
    source = tmp_path / "source.json"
    queue = tmp_path / "daily_slip_queue.json"
    ledger = tmp_path / "telegram_published_slips.json"
    invalid = _slip(0)
    invalid["legs"][1]["model_price_edge"] = 0.019
    _write(source, {"generated_at": "edge-gate", "slips": [invalid]})

    state = prepare_daily_queue(source, queue, ledger)

    assert state["items"] == []
    assert state["queue_rejected_count"] == 1
