import json
from datetime import datetime, timedelta, timezone
import pytest
import telegram_slip_publisher as publisher
from telegram_slip_publisher import (
    _format_slip, _validate_slip_for_publish,
    _slip_fingerprint, _load_ledger, _save_ledger,
)

def sample_slip():
    return {
        "slip_number": 1, "leg_count": 3, "combined_odds": 2.8,
        "legs": [
            {
                "sport_name": "Football", "competition": "Premier League",
                "participant_a": f"Team {i}", "participant_b": f"Opponent {i}",
                "market": "1x2", "selection": f"Team {i}", "odds": 1.4, "point": None,
                "kickoff": "2026-12-10T18:00:00Z",
                "price_checked_at": "2026-12-09T17:00:00Z",
                "bookmakers": ["Book A", "Book B", "Book C"],
            } for i in range(1, 4)
        ],
    }

def test_formats_three_legs_with_sources_and_timestamps():
    message = _format_slip(sample_slip(), "2026-12-09T17:05:00Z")
    assert message.count("vs") == 3
    assert message.count("Price checked: 2026-12-09 17:00 UTC") == 3
    assert message.count("Price sources: Book A, Book B, Book C") == 3
    assert "Combined odds: 2.8" in message

def test_rejects_one_leg_slip():
    slip = sample_slip()
    slip["legs"] = slip["legs"][:1]
    slip["leg_count"] = 1
    with pytest.raises(ValueError, match="two or three"):
        _format_slip(slip, "2026-12-09T17:05:00Z")


def test_formats_two_leg_slip_and_uses_two_fixture_identity():
    slip = sample_slip()
    slip["legs"] = slip["legs"][:2]
    slip["leg_count"] = 2
    message = _format_slip(slip, "2026-12-09T17:05:00Z")
    assert "SPORTS MACHINE | 2-LEG SLIP" in message
    assert message.count("vs") == 2
    now = datetime(2026, 12, 9, 18, 0, tzinfo=timezone.utc)
    for i, leg in enumerate(slip["legs"], 1):
        leg["event_id"] = f"two-leg-event-{i}"
        leg["price_checked_at"] = (now - timedelta(minutes=4)).isoformat()
        leg["kickoff"] = (now + timedelta(hours=i)).isoformat()
    _validate_slip_for_publish(slip, now=now)
    assert len(_slip_fingerprint(slip)) == 64


def test_publish_validation_accepts_three_fresh_distinct_future_fixtures():
    now = datetime(2026, 12, 9, 18, 0, tzinfo=timezone.utc)
    slip = sample_slip()
    for i, leg in enumerate(slip["legs"], 1):
        leg["event_id"] = f"event-{i}"
        leg["price_checked_at"] = (now - timedelta(minutes=4)).isoformat()
        leg["kickoff"] = (now + timedelta(hours=i)).isoformat()
    _validate_slip_for_publish(slip, now=now)


def test_booking_code_validation_ignores_stale_research_prices_but_checks_kickoff():
    now = datetime(2026, 12, 9, 18, 0, tzinfo=timezone.utc)
    slip = sample_slip()
    for i, leg in enumerate(slip["legs"], 1):
        leg["event_id"] = f"event-{i}"
        leg["price_checked_at"] = (now - timedelta(days=30)).isoformat()
        leg["kickoff"] = (now + timedelta(hours=i)).isoformat()
    _validate_slip_for_publish(slip, now=now, require_fresh_prices=False)


def test_publish_validation_rejects_stale_price():
    now = datetime(2026, 12, 9, 18, 0, tzinfo=timezone.utc)
    slip = sample_slip()
    for i, leg in enumerate(slip["legs"], 1):
        leg["event_id"] = f"event-{i}"
        leg["kickoff"] = (now + timedelta(hours=i)).isoformat()
        leg["price_checked_at"] = (now - timedelta(minutes=16)).isoformat()
    with pytest.raises(ValueError, match="stale"):
        _validate_slip_for_publish(slip, now=now)


def test_publish_validation_rejects_duplicate_fixture():
    now = datetime(2026, 12, 9, 18, 0, tzinfo=timezone.utc)
    slip = sample_slip()
    for leg in slip["legs"]:
        leg["event_id"] = "same-event"
        leg["price_checked_at"] = (now - timedelta(minutes=2)).isoformat()
        leg["kickoff"] = (now + timedelta(hours=2)).isoformat()
    with pytest.raises(ValueError, match="distinct fixtures"):
        _validate_slip_for_publish(slip, now=now)


def test_publish_validation_rejects_same_real_fixture_with_different_provider_ids():
    now = datetime(2026, 12, 9, 18, 0, tzinfo=timezone.utc)
    slip = sample_slip()
    for i, leg in enumerate(slip["legs"], 1):
        leg["event_id"] = f"provider-event-{i}"
        leg["price_checked_at"] = (now - timedelta(minutes=2)).isoformat()
        leg["kickoff"] = (now + timedelta(hours=2)).isoformat()
    # Two providers assigned different IDs to the same underlying fixture.
    slip["legs"][1]["participant_a"] = slip["legs"][0]["participant_a"]
    slip["legs"][1]["participant_b"] = slip["legs"][0]["participant_b"]
    with pytest.raises(ValueError, match="distinct fixtures"):
        _validate_slip_for_publish(slip, now=now)


def test_publish_validation_rejects_started_or_near_kickoff_fixture():
    now = datetime(2026, 12, 9, 18, 0, tzinfo=timezone.utc)
    slip = sample_slip()
    for i, leg in enumerate(slip["legs"], 1):
        leg["event_id"] = f"event-{i}"
        leg["price_checked_at"] = (now - timedelta(minutes=2)).isoformat()
        leg["kickoff"] = (now + timedelta(minutes=3)).isoformat()
    with pytest.raises(ValueError, match="started or is too close"):
        _validate_slip_for_publish(slip, now=now)


def test_formats_line_point_so_over_under_is_unambiguous():
    slip = sample_slip()
    for leg in slip["legs"]:
        leg["market"] = "totals"
        leg["selection"] = "Under"
        leg["point"] = 2.5
    message = _format_slip(slip, "2026-12-09T17:05:00Z")
    assert message.count("Under (line 2.5) @ 1.4") == 3


def test_rejects_line_market_without_point():
    slip = sample_slip()
    slip["legs"][0]["market"] = "totals"
    slip["legs"][0]["point"] = None
    with pytest.raises(ValueError, match="missing its handicap/total point"):
        _format_slip(slip, "2026-12-09T17:05:00Z")


def test_fingerprint_ignores_leg_order_and_uses_distinct_fixtures():
    slip = sample_slip()
    for i, leg in enumerate(slip["legs"], 1):
        leg["event_id"] = f"event-{i}"
    first = _slip_fingerprint(slip)
    slip["legs"].reverse()
    assert _slip_fingerprint(slip) == first


def test_fingerprint_rejects_duplicate_event_ids():
    slip = sample_slip()
    for leg in slip["legs"]:
        leg["event_id"] = "same-event"
    with pytest.raises(ValueError, match="three distinct"):
        _slip_fingerprint(slip)


def test_fingerprint_rejects_duplicate_real_fixture_with_different_provider_ids():
    slip = sample_slip()
    for i, leg in enumerate(slip["legs"], 1):
        leg["event_id"] = f"provider-event-{i}"
    slip["legs"][1]["participant_a"] = slip["legs"][0]["participant_a"]
    slip["legs"][1]["participant_b"] = slip["legs"][0]["participant_b"]
    with pytest.raises(ValueError, match="three distinct"):
        _slip_fingerprint(slip)


def test_publication_ledger_round_trips(tmp_path):
    path = tmp_path / "telegram_published_slips.json"
    ledger = _load_ledger(path)
    ledger["published"].append({"fingerprint": "abc", "message_id": 12})
    _save_ledger(path, ledger)
    assert _load_ledger(path) == ledger


def test_corrupt_publication_ledger_fails_closed(tmp_path):
    path = tmp_path / "telegram_published_slips.json"
    path.write_text("{broken", encoding="utf-8")
    with pytest.raises(ValueError):
        _load_ledger(path)


def test_main_sends_once_and_skips_same_fixture_set_on_rerun(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    now = datetime.now(timezone.utc)
    slip = sample_slip()
    for i, leg in enumerate(slip["legs"], 1):
        leg["event_id"] = f"event-{i}"
        leg["price_checked_at"] = (now - timedelta(minutes=1)).isoformat()
        leg["kickoff"] = (now + timedelta(hours=i)).isoformat()
    source = tmp_path / "automatic_multi_sport_slips.json"
    source.write_text(json.dumps({
        "generated_at": now.isoformat(),
        "slips": [slip],
    }), encoding="utf-8")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "@test-channel")
    sent = []
    monkeypatch.setattr(publisher, "_send", lambda token, chat, message: sent.append(message) or 99)

    first = publisher.main()
    second = publisher.main()

    assert first["status"] == "sent"
    assert first["messages_sent"] == 1
    assert second["messages_sent"] == 0
    assert second["slips_skipped_duplicate"] == 1
    assert "already published" in second["message"]
    assert len(sent) == 1
    ledger = json.loads((tmp_path / "telegram_published_slips.json").read_text(encoding="utf-8"))
    archived = ledger["published"][0]
    assert archived["slip"] == slip
    assert archived["result_notified"] is False
    assert archived["settlement_status"] == "PENDING"



def test_formats_verified_fansport_booking_code():
    message = _format_slip(
        sample_slip(), "2026-12-09T17:05:00Z",
        booking={"verified": True, "code": "A1B2C", "total_odds": "7.18"},
    )
    assert "FANSPORT BOOKING CODE: A1B2C" in message
    assert "verified by bookmaker slip load-back" in message
    assert "FanSport combined odds: 7.18" in message
    assert "Leg odds above are the Sports Machine multi-bookmaker research snapshot" in message
    assert "this code uses FanSport's own slip prices" in message


def test_send_attaches_tappable_copy_button_for_verified_booking_code(monkeypatch):
    captured = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({
                "ok": True,
                "result": {"message_id": 77},
            }).encode("utf-8")

    def fake_urlopen(request, timeout):
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(publisher.urllib.request, "urlopen", fake_urlopen)
    message = publisher._TelegramMessage(
        "SPORTS MACHINE | 3-LEG SLIP",
        booking={"verified": True, "code": "A1B2C"},
    )

    assert publisher._send("test-token", "@test-channel", message) == 77
    button = captured["payload"]["reply_markup"]["inline_keyboard"][0][0]
    assert button["text"] == "📋 Copy booking code"
    assert button["copy_text"]["text"] == "A1B2C"


def test_required_fansport_code_blocks_publication_when_api_key_missing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    now = datetime.now(timezone.utc)
    slip = sample_slip()
    for i, leg in enumerate(slip["legs"], 1):
        leg["event_id"] = f"event-{i}"
        leg["price_checked_at"] = (now - timedelta(minutes=1)).isoformat()
        leg["kickoff"] = (now + timedelta(hours=i)).isoformat()
    (tmp_path / "automatic_multi_sport_slips.json").write_text(
        json.dumps({"generated_at": now.isoformat(), "slips": [slip]}),
        encoding="utf-8",
    )
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "@test-channel")
    monkeypatch.setenv("REQUIRE_FANSPORT_BOOKING_CODE", "true")
    monkeypatch.setenv("ATTEMPT_BOOKING_CODE", "true")
    monkeypatch.delenv("FANSPORT_MBC_API_KEY", raising=False)
    sent = []
    monkeypatch.setattr(publisher, "_send", lambda *args: sent.append(args) or 101)

    report = publisher.main()

    assert report["messages_sent"] == 0
    assert report["slips_skipped_fansport_unavailable"] == 1
    assert sent == []


def test_formats_odds_tier_market_signal_and_intensity_status():
    slip = sample_slip()
    slip.update({
        "odds_tier": "HIGH_ODDS",
        "market_estimate_band": "LOWER",
        "estimated_probability": 0.18,
    })
    for leg in slip["legs"]:
        leg.update({
            "best_price_bookmaker": "Book A",
            "market_consensus_probability": 0.60,
            "market_consensus_band": "MODERATE",
            "market_price_edge": 0.04,
            "match_intensity_status": "NOT_ASSESSED",
        })
    message = _format_slip(slip, "2026-12-09T17:05:00Z")
    assert "Odds tier: HIGH_ODDS" in message
    assert "Combined market estimate: 18.00%" in message
    assert message.count("Market consensus: 60.0% (MODERATE)") == 3
    assert message.count("Price signal: +4.0%") == 3
    assert message.count("Match intensity: NOT ASSESSED") == 3


def test_publisher_falls_back_to_verified_mybetcode_when_fansport_unavailable(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    now = datetime.now(timezone.utc)
    slip = sample_slip()
    for i, leg in enumerate(slip["legs"], 1):
        leg["event_id"] = f"event-{i}"
        leg["price_checked_at"] = (now - timedelta(minutes=1)).isoformat()
        leg["kickoff"] = (now + timedelta(hours=i)).isoformat()
    (tmp_path / "automatic_multi_sport_slips.json").write_text(
        json.dumps({"generated_at": now.isoformat(), "slips": [slip]}),
        encoding="utf-8",
    )
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "@test-channel")
    monkeypatch.setenv("REQUIRE_VERIFIED_BOOKING_CODE", "true")
    monkeypatch.setenv("ATTEMPT_BOOKING_CODE", "true")
    monkeypatch.delenv("FANSPORT_MBC_API_KEY", raising=False)
    monkeypatch.setenv("MYBETCODE_API_KEY", "test-key")
    monkeypatch.setenv("MYBETCODE_LIVE_BOOKING_ENABLED", "true")
    import mybetcode_booking
    monkeypatch.setattr(mybetcode_booking, "create_mybetcode_booking_code", lambda *args: {
        "provider": "MyBetCode", "bookmaker": "sportybet:ke",
        "code": "ABC123", "verified": True, "total_odds": 5.7,
    })
    sent = []
    monkeypatch.setattr(publisher, "_send", lambda token, chat, message: sent.append(message) or 202)

    report = publisher.main()

    assert report["status"] == "sent"
    assert report["messages_sent"] == 1
    assert "VERIFIED BOOKING CODE (MyBetCode): ABC123" in sent[0]
    assert "Bookmaker: sportybet:ke | Code verified by bookmaker slip load-back." in sent[0]



def test_mybetcode_test_only_key_is_never_used_for_live_booking(monkeypatch):
    monkeypatch.setenv("ATTEMPT_BOOKING_CODE", "true")
    monkeypatch.setenv("MYBETCODE_API_KEY", "test-only-key")
    monkeypatch.delenv("MYBETCODE_LIVE_BOOKING_ENABLED", raising=False)
    monkeypatch.delenv("FANSPORT_MBC_API_KEY", raising=False)
    monkeypatch.delenv("FANSPORT_MBC_API_KEYS", raising=False)
    import mybetcode_booking
    monkeypatch.setattr(
        mybetcode_booking, "create_mybetcode_booking_code",
        lambda *args: (_ for _ in ()).throw(AssertionError("test key must not create a live code")),
    )

    booking, failures = publisher._attempt_booking_code(
        sample_slip(), blocked_keys={"Manage Bet Codes": set(), "MyBetCode": set()},
    )

    assert booking["verified"] is False
    assert any("test-mode keys only" in item.get("error", "") for item in failures)


def test_main_reports_stale_price_rejections_without_attempting_booking(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    now = datetime.now(timezone.utc)
    slip = sample_slip()
    for i, leg in enumerate(slip["legs"], 1):
        leg["event_id"] = f"event-{i}"
        leg["price_checked_at"] = (now - timedelta(minutes=90)).isoformat()
        leg["kickoff"] = (now + timedelta(hours=i)).isoformat()
    (tmp_path / "automatic_multi_sport_slips.json").write_text(
        json.dumps({"generated_at": now.isoformat(), "slips": [slip]}),
        encoding="utf-8",
    )
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "@test-channel")
    sent = []
    monkeypatch.setattr(publisher, "_send", lambda *args: sent.append(args) or 303)

    report = publisher.main()

    assert report["messages_sent"] == 0
    assert report["slips_rejected_stale_or_invalid"] == 1
    assert report["slips_rejected_stale_price"] == 1
    assert report["slips_rejected_invalid_timing"] == 0
    assert "Stale/missing price timestamps: 1" in report["message"]
    assert sent == []




def test_booking_api_key_rotation_skips_credit_exhausted_key(tmp_path, monkeypatch):
    monkeypatch.setenv("ATTEMPT_BOOKING_CODE", "true")
    monkeypatch.setenv("FANSPORT_MBC_API_KEY", "key-one")
    monkeypatch.setenv("FANSPORT_MBC_API_KEYS", "key-two,key-three")
    monkeypatch.delenv("MYBETCODE_API_KEY", raising=False)
    monkeypatch.delenv("MYBETCODE_API_KEYS", raising=False)
    import fansport_booking
    calls = []
    def create(slip, key):
        calls.append(key)
        if key == "key-one":
            raise RuntimeError("1 usable credit(s) remaining; a verified code requires 2.")
        if key == "key-two":
            return {"bookmaker": "FanSport", "code": "ROTATED123", "verified": True}
        raise AssertionError("Third key should not be used after a verified code.")
    monkeypatch.setattr(fansport_booking, "create_fansport_booking_code", create)
    blocked = {"Manage Bet Codes": set(), "MyBetCode": set()}

    booking, failures = publisher._attempt_booking_code(sample_slip(), blocked)

    assert booking["verified"] is True
    assert booking["code"] == "ROTATED123"
    assert calls == ["key-one", "key-two"]
    assert blocked["Manage Bet Codes"] == {"key-one"}
    assert len(failures) == 1


def test_rate_limited_mybetcode_key_is_not_retried_for_each_candidate(monkeypatch):
    monkeypatch.delenv("FANSPORT_MBC_API_KEY", raising=False)
    monkeypatch.delenv("FANSPORT_MBC_API_KEYS", raising=False)
    monkeypatch.setenv("ATTEMPT_BOOKING_CODE", "true")
    monkeypatch.setenv("MYBETCODE_API_KEY", "my-key-one")
    monkeypatch.setenv("MYBETCODE_LIVE_BOOKING_ENABLED", "true")
    monkeypatch.delenv("MYBETCODE_API_KEYS", raising=False)
    import mybetcode_booking
    calls = []
    def create(slip, key):
        calls.append(key)
        raise RuntimeError('MyBetCode rejected /generate (HTTP 429): {"error":"Rate limit exceeded."}')
    monkeypatch.setattr(mybetcode_booking, "create_mybetcode_booking_code", create)
    cooldowns = {"version": 1, "providers": {}}
    blocked = {"Manage Bet Codes": set(), "MyBetCode": set()}
    first, first_failures = publisher._attempt_booking_code(
        sample_slip(), blocked, cooldowns
    )
    # A provider rate-limit response blocks this key for the rest of this run,
    # but no locally invented 24-hour cooldown survives into another run.
    second, second_failures = publisher._attempt_booking_code(
        sample_slip(), blocked, cooldowns
    )

    assert first["verified"] is False
    assert second["verified"] is False
    assert calls == ["my-key-one"]
    assert publisher._booking_key_id("my-key-one") not in cooldowns["providers"].get("MyBetCode", {})


def test_verified_booking_stream_attempts_live_code_when_research_prices_are_stale(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    now = datetime.now(timezone.utc)
    slip = sample_slip()
    for i, leg in enumerate(slip["legs"], 1):
        leg["event_id"] = f"event-{i}"
        leg["price_checked_at"] = (now - timedelta(days=30)).isoformat()
        leg["kickoff"] = (now + timedelta(hours=i)).isoformat()
    (tmp_path / "automatic_multi_sport_slips.json").write_text(
        json.dumps({"generated_at": now.isoformat(), "slips": [slip]}),
        encoding="utf-8",
    )
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "@test-channel")
    monkeypatch.setenv("REQUIRE_VERIFIED_BOOKING_CODE", "true")
    monkeypatch.setenv("ATTEMPT_BOOKING_CODE", "true")
    monkeypatch.setenv("FANSPORT_MBC_API_KEY", "test-key")
    import fansport_booking
    monkeypatch.setattr(fansport_booking, "create_fansport_booking_code", lambda *args: {
        "provider": "Manage Bet Codes", "bookmaker": "FanSport",
        "code": "LIVE123", "verified": True, "total_odds": "4.20",
    })
    sent = []
    monkeypatch.setattr(publisher, "_send", lambda token, chat, message: sent.append(message) or 505)

    report = publisher.main()

    assert report["status"] == "sent"
    assert report["messages_sent"] == 1
    assert report["research_price_freshness_required"] is False
    assert "FANSPORT BOOKING CODE: LIVE123" in sent[0]


def test_mixed_sport_publication_skips_booking_lookup_when_disabled(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    now = datetime.now(timezone.utc)
    slip = sample_slip()
    for i, leg in enumerate(slip["legs"], 1):
        leg["event_id"] = f"event-{i}"
        leg["price_checked_at"] = (now - timedelta(minutes=1)).isoformat()
        leg["kickoff"] = (now + timedelta(hours=i)).isoformat()
    (tmp_path / "automatic_multi_sport_slips.json").write_text(
        json.dumps({"generated_at": now.isoformat(), "slips": [slip]}),
        encoding="utf-8",
    )
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "@test-channel")
    monkeypatch.setenv("ATTEMPT_BOOKING_CODE", "false")
    monkeypatch.delenv("FANSPORT_MBC_API_KEY", raising=False)
    monkeypatch.delenv("MYBETCODE_API_KEY", raising=False)
    sent = []
    monkeypatch.setattr(publisher, "_send", lambda token, chat, message: sent.append(message) or 404)

    report = publisher.main()

    assert report["status"] == "sent"
    assert report["messages_sent"] == 1
    assert "Booking-code lookup was not enabled for this run" in sent[0]



def test_required_booking_code_reports_not_authorized_when_attempts_are_disabled(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    now = datetime.now(timezone.utc)
    slip = sample_slip()
    for i, leg in enumerate(slip["legs"], 1):
        leg["event_id"] = f"event-{i}"
        leg["price_checked_at"] = (now - timedelta(minutes=1)).isoformat()
        leg["kickoff"] = (now + timedelta(hours=i)).isoformat()
    (tmp_path / "automatic_multi_sport_slips.json").write_text(
        json.dumps({"generated_at": now.isoformat(), "slips": [slip]}),
        encoding="utf-8",
    )
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "@test-channel")
    monkeypatch.setenv("REQUIRE_VERIFIED_BOOKING_CODE", "true")
    monkeypatch.setenv("ATTEMPT_BOOKING_CODE", "false")
    monkeypatch.delenv("FANSPORT_MBC_API_KEY", raising=False)
    monkeypatch.delenv("MYBETCODE_API_KEY", raising=False)
    sent = []
    monkeypatch.setattr(publisher, "_send", lambda *args: sent.append(args) or 404)

    report = publisher.main()

    assert report["status"] == "booking_code_attempt_not_authorized"
    assert report["booking_code_attempts"] == 0
    assert report["slips_skipped_booking_attempt_disabled"] == 1
    assert report["slips_skipped_fansport_unavailable"] == 0
    assert "No booking provider was contacted" in report["message"]
    assert sent == []


def test_legacy_publication_ledger_migrates_only_with_complete_fingerprints(tmp_path):
    path = tmp_path / "telegram_published_slips.json"
    path.write_text(json.dumps({
        "published": [{
            "fingerprint": "known-fingerprint",
            "event_ids": ["event-a", "event-b", "event-c"],
            "message_ids": [2, 3, 4],
        }]
    }), encoding="utf-8")
    ledger = _load_ledger(path)
    assert ledger["version"] == 1
    assert ledger["published"][0]["fingerprint"] == "known-fingerprint"


def test_legacy_publication_ledger_with_incomplete_rows_fails_closed(tmp_path):
    path = tmp_path / "telegram_published_slips.json"
    path.write_text(json.dumps({
        "published": [{"message_id": 12}]
    }), encoding="utf-8")
    with pytest.raises(ValueError, match="cannot be safely migrated"):
        _load_ledger(path)

def test_betpawa_is_prioritised_over_sportybet_when_both_are_enabled(monkeypatch):
    import telegram_slip_publisher as publisher
    import betpawa_direct_booking
    import sportybet_direct_booking

    monkeypatch.setenv("ATTEMPT_BOOKING_CODE", "true")
    monkeypatch.setenv("SPORTYBET_DIRECT_BOOKING_ENABLED", "true")
    monkeypatch.setenv("BETPAWA_DIRECT_BOOKING_ENABLED", "true")
    monkeypatch.delenv("FANSPORT_MBC_API_KEY", raising=False)
    monkeypatch.delenv("FANSPORT_MBC_API_KEYS", raising=False)
    monkeypatch.delenv("MYBETCODE_API_KEY", raising=False)
    monkeypatch.delenv("MYBETCODE_API_KEYS", raising=False)
    calls = {"betpawa": 0, "sportybet": 0}

    def betpawa_booking(slip):
        calls["betpawa"] += 1
        return {
            "provider": "BetPawa Kenya Direct", "bookmaker": "BetPawa Kenya",
            "code": "BP12345", "verified": True, "selection_count": 3,
        }

    def sportybet_booking(slip):
        calls["sportybet"] += 1
        return {
            "provider": "SportyBet Direct", "bookmaker": "SportyBet Kenya",
            "code": "SB12345", "verified": True, "selection_count": 3,
        }

    monkeypatch.setattr(betpawa_direct_booking, "create_betpawa_kenya_booking_code", betpawa_booking)
    monkeypatch.setattr(sportybet_direct_booking, "create_sportybet_booking_code", sportybet_booking)

    booking, failures = publisher._attempt_booking_code(sample_slip(), blocked_keys={})
    assert booking["verified"] is True
    assert booking["bookmaker"] == "BetPawa Kenya"
    assert calls == {"betpawa": 1, "sportybet": 0}
    assert failures == []

def test_betpawa_unverified_write_enters_persistent_cooldown(monkeypatch):
    import telegram_slip_publisher as publisher
    import betpawa_direct_booking

    monkeypatch.setenv("ATTEMPT_BOOKING_CODE", "true")
    monkeypatch.setenv("SPORTYBET_DIRECT_BOOKING_ENABLED", "false")
    monkeypatch.setenv("BETPAWA_DIRECT_BOOKING_ENABLED", "true")
    monkeypatch.delenv("FANSPORT_MBC_API_KEY", raising=False)
    monkeypatch.delenv("FANSPORT_MBC_API_KEYS", raising=False)
    monkeypatch.delenv("MYBETCODE_API_KEY", raising=False)
    monkeypatch.delenv("MYBETCODE_API_KEYS", raising=False)
    calls = []

    def failed_write(slip):
        calls.append(1)
        raise betpawa_direct_booking.BetPawaBookingError(
            "BetPawa booking write attempted but exact load-back verification failed."
        )

    monkeypatch.setattr(betpawa_direct_booking, "create_betpawa_kenya_booking_code", failed_write)
    cooldowns = {"version": 1, "providers": {}}
    publisher._attempt_booking_code(sample_slip(), blocked_keys={}, cooldowns=cooldowns)
    assert len(calls) == 1
    assert "global_v2" in cooldowns["providers"]["BetPawa Direct Kenya"]

    publisher._attempt_booking_code(sample_slip(), blocked_keys={}, cooldowns=cooldowns)
    assert len(calls) == 1


def test_ambiguous_telegram_send_is_recorded_and_not_reminted_on_rerun(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    now = datetime.now(timezone.utc)
    slip = sample_slip()
    for i, leg in enumerate(slip["legs"], 1):
        leg["event_id"] = f"ambiguous-event-{i}"
        leg["price_checked_at"] = (now - timedelta(minutes=1)).isoformat()
        leg["kickoff"] = (now + timedelta(hours=i)).isoformat()
    (tmp_path / "automatic_multi_sport_slips.json").write_text(json.dumps({
        "generated_at": now.isoformat(), "slips": [slip],
    }), encoding="utf-8")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "@test-channel")
    monkeypatch.setenv("ATTEMPT_BOOKING_CODE", "true")
    booking_calls = []
    send_calls = []

    def create_code(*args, **kwargs):
        booking_calls.append(1)
        return ({"verified": True, "code": "PRIVATE-CODE-DO-NOT-STORE",
                 "provider": "Test Provider", "bookmaker": "Test Book"}, [])

    def ambiguous_send(*args, **kwargs):
        send_calls.append(1)
        raise ConnectionResetError("connection reset after request")

    monkeypatch.setattr(publisher, "_attempt_booking_code", create_code)
    monkeypatch.setattr(publisher, "_send", ambiguous_send)
    with pytest.raises(ConnectionResetError):
        publisher.main()

    ledger_path = tmp_path / "telegram_published_slips.json"
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    assert ledger["published"][0]["delivery_state"] == "unknown"
    assert ledger["published"][0]["booking_provider"] == "Test Provider"
    assert "PRIVATE-CODE-DO-NOT-STORE" not in ledger_path.read_text(encoding="utf-8")

    def must_not_mint_again(*args, **kwargs):
        raise AssertionError("ambiguous delivery must not mint a second booking code")

    monkeypatch.setattr(publisher, "_attempt_booking_code", must_not_mint_again)
    second = publisher.main()
    assert second["slips_skipped_duplicate"] == 1
    assert booking_calls == [1]
    assert send_calls == [1]


def test_booking_code_attempts_are_disabled_by_default(monkeypatch):
    monkeypatch.delenv("ATTEMPT_BOOKING_CODE", raising=False)
    monkeypatch.setenv("FANSPORT_MBC_API_KEY", "must-not-be-used")
    import fansport_booking
    def unexpected_booking(*args, **kwargs):
        raise AssertionError("booking provider must not be called without explicit approval")
    monkeypatch.setattr(fansport_booking, "create_fansport_booking_code", unexpected_booking)

    booking, failures = publisher._attempt_booking_code(sample_slip(), blocked_keys={})

    assert booking["verified"] is False
    assert "disabled" in booking["error"].lower()
    assert failures == []


def test_publisher_attempts_only_one_slip_per_run_even_when_first_provider_fails(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    now = datetime.now(timezone.utc)
    slips = []
    for index in range(2):
        slip = sample_slip()
        for leg_index, leg in enumerate(slip["legs"], 1):
            leg["event_id"] = f"attempt-limit-{index}-{leg_index}"
            leg["price_checked_at"] = (now - timedelta(minutes=1)).isoformat()
            leg["kickoff"] = (now + timedelta(hours=leg_index + index)).isoformat()
        slips.append(slip)
    (tmp_path / "automatic_multi_sport_slips.json").write_text(
        json.dumps({"generated_at": now.isoformat(), "slips": slips}), encoding="utf-8"
    )
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "@test-channel")
    monkeypatch.setenv("REQUIRE_VERIFIED_BOOKING_CODE", "true")
    monkeypatch.setenv("ATTEMPT_BOOKING_CODE", "true")
    monkeypatch.setenv("MAX_BOOKING_CODE_ATTEMPTS_PER_RUN", "1")
    calls = []
    monkeypatch.setattr(
        publisher, "_attempt_booking_code",
        lambda *args, **kwargs: (calls.append(1) or {"verified": False, "error": "no exact match"}, []),
    )

    report = publisher.main()

    assert calls == [1]
    assert report["booking_code_attempts"] == 1
    assert report["slips_skipped_fansport_unavailable"] == 1
    assert report["slips_skipped_booking_attempt_limit"] == 1
    assert "per-run booking-attempt limit was reached" in report["message"]
    assert report["messages_sent"] == 0


def test_ambiguous_fansport_write_stops_fallback_to_mybetcode(monkeypatch):
    monkeypatch.setenv("ATTEMPT_BOOKING_CODE", "true")
    monkeypatch.setenv("FANSPORT_MBC_API_KEY", "fansport-key")
    monkeypatch.setenv("MYBETCODE_API_KEY", "mybetcode-key")
    monkeypatch.setenv("MYBETCODE_LIVE_BOOKING_ENABLED", "true")
    import fansport_booking
    import mybetcode_booking
    monkeypatch.setattr(
        fansport_booking, "create_fansport_booking_code",
        lambda *args: (_ for _ in ()).throw(RuntimeError("booking code was not verified by load-back")),
    )
    monkeypatch.setattr(
        mybetcode_booking, "create_mybetcode_booking_code",
        lambda *args: (_ for _ in ()).throw(AssertionError("fallback must stop after ambiguous write")),
    )

    booking, failures = publisher._attempt_booking_code(
        sample_slip(), blocked_keys={"Manage Bet Codes": set(), "MyBetCode": set()},
        cooldowns={"version": 1, "providers": {}},
    )

    assert booking["verified"] is False
    assert booking["stop_run"] is True
    assert "not verified by load-back" in booking["error"]
    assert failures


def test_legacy_persisted_cooldown_does_not_block_a_fresh_booking_attempt(monkeypatch):
    from types import SimpleNamespace
    import booking_provider_adapters

    monkeypatch.setenv("ATTEMPT_BOOKING_CODE", "true")
    monkeypatch.setenv("FANSPORT_MBC_API_KEY", "cooling-key")
    monkeypatch.delenv("FANSPORT_MBC_API_KEYS", raising=False)
    monkeypatch.delenv("MYBETCODE_API_KEY", raising=False)
    monkeypatch.delenv("MYBETCODE_API_KEYS", raising=False)
    calls = []

    class FakeProvider:
        def create_booking_code(self, slip, credential):
            calls.append(credential)
            return SimpleNamespace(
                verified=False,
                stop_fallback=False,
                error="HTTP 401",
                status=SimpleNamespace(value="unavailable"),
            )

    monkeypatch.setattr(booking_provider_adapters, "ManageBetCodesProvider", FakeProvider)
    until = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
    cooldowns = {
        "version": 1,
        "providers": {
            "Manage Bet Codes": {
                publisher._booking_key_id("cooling-key"): until,
            },
        },
    }

    booking, failures = publisher._attempt_booking_code(
        sample_slip(),
        {"Manage Bet Codes": set(), "MyBetCode": set()},
        cooldowns,
    )

    assert booking["verified"] is False
    assert calls == ["cooling-key"]
    assert not any(item.get("skip_reason") == "active_persisted_cooldown" for item in failures)
    assert "cooling-key" not in str(failures)


def test_legacy_persisted_cooldowns_are_ignored_and_not_rewritten(tmp_path):
    cooldown_path = tmp_path / "booking_provider_cooldowns.json"
    cooldown_path.write_text(json.dumps({
        "version": 1,
        "providers": {
            "Manage Bet Codes": {
                "old-key-hash": "2099-01-01T00:00:00+00:00"
            }
        }
    }), encoding="utf-8")

    assert publisher._load_booking_cooldowns(cooldown_path) == {
        "version": 1, "providers": {}
    }

    new_path = tmp_path / "new_cooldowns.json"
    publisher._save_booking_cooldowns(new_path, {
        "version": 1, "providers": {"Manage Bet Codes": {"key": "2099-01-01T00:00:00+00:00"}}
    })
    assert not new_path.exists()



def test_validated_independent_model_gate_rejects_market_consensus_only_slips():
    from telegram_slip_publisher import _has_validated_independent_model

    slip = sample_slip()
    assert _has_validated_independent_model(slip) is False

    for leg in slip["legs"]:
        leg["probability_source"] = "mean_no_vig_bookmaker_consensus"
        leg["model_probability"] = 0.75
        leg["model_version"] = "independent_elo_v1"
    assert _has_validated_independent_model(slip) is False
