import json
import pytest
from datetime import datetime, timezone

import settle_telegram_slips as runner
from slip_results import parse_final_score, settle_leg, summarize_slip


def _leg(event_id, selection, market="1x2", point=None):
    return {
        "event_id": event_id,
        "competition_id": "eng_premier_league",
        "sport": "football",
        "participant_a": "Alpha FC",
        "participant_b": "Beta FC",
        "kickoff": "2026-12-09T18:00:00Z",
        "market": market,
        "selection": selection,
        "point": point,
        "odds": 1.5,
    }


def test_parse_final_score_requires_completed_and_both_participants():
    event = {
        "completed": True,
        "home_team": "Alpha FC",
        "away_team": "Beta FC",
        "scores": [{"name": "Alpha FC", "score": "2"}, {"name": "Beta FC", "score": "1"}],
    }
    assert parse_final_score(event) == (2, 1)
    event["completed"] = False
    assert parse_final_score(event) is None


def test_settle_winner_totals_handicap_and_void():
    assert settle_leg(_leg("1", "Alpha FC"), (2, 1))["status"] == "WON"
    assert settle_leg(_leg("1", "Beta FC"), (2, 1))["status"] == "LOST"
    assert settle_leg(_leg("1", "Over", "totals", 2.5), (2, 1))["status"] == "WON"
    assert settle_leg(_leg("1", "Under", "totals", 3.0), (2, 1))["status"] == "VOID"
    assert settle_leg(_leg("1", "Alpha FC (+1.5)", "spread", 1.5), (0, 1))["status"] == "WON"
    assert settle_leg(_leg("1", "Alpha FC (+1.5)", "spread", 1.5), (0, 2))["status"] == "LOST"


def test_slip_waits_for_all_legs_and_keeps_void_leg():
    assert summarize_slip([
        {"status": "WON"}, {"status": "PENDING"}, {"status": "WON"}
    ]) == "PENDING"
    assert summarize_slip([
        {"status": "WON"}, {"status": "VOID"}, {"status": "WON"}
    ]) == "WON"
    assert summarize_slip([
        {"status": "VOID"}, {"status": "VOID"}, {"status": "VOID"}
    ]) == "VOID"
    assert summarize_slip([
        {"status": "WON"}, {"status": "LOST"}, {"status": "WON"}
    ]) == "LOST"


def test_results_runner_sends_one_message_only_after_all_legs_finish(tmp_path, monkeypatch):
    ledger_path = tmp_path / "ledger.json"
    monkeypatch.setenv("TELEGRAM_PUBLISHED_LEDGER", str(ledger_path))
    sent = []
    monkeypatch.setattr(runner, "_send", lambda token, chat, message: sent.append(message) or 700 + len(sent))

    class FakeAdapter:
        def __init__(self, completed):
            self.completed = completed
            self.calls = []

        def fetch_scores(self, *, sport_key, days_from):
            self.calls.append(sport_key)
            events = []
            for i in range(1, 4):
                events.append({
                    "id": f"event-{i}",
                    "commence_time": "2026-12-09T18:00:00Z",
                    "home_team": "Alpha FC",
                    "away_team": "Beta FC",
                    "completed": self.completed,
                    "scores": [{"name": "Alpha FC", "score": "2"}, {"name": "Beta FC", "score": "1"}],
                })
            return {"events": events}

    slip = {
        "slip_number": 9,
        "combined_odds": 3.0,
        "legs": [_leg(f"event-{i}", "Alpha FC") for i in range(1, 4)],
    }
    ledger = {"version": 1, "published": [{
        "fingerprint": "abc", "slip": slip, "result_notified": False, "leg_results": [],
    }]}
    mappings = [{"competition_id": "eng_premier_league", "provider_sport_key": "soccer_epl"}]

    pending = runner.settle_ledger(
        ledger, mappings, FakeAdapter(False), token="token", chat_id="@channel",
        now=datetime(2026, 12, 9, 20, 0, tzinfo=timezone.utc),
    )
    assert pending["result_messages_sent"] == 0
    assert len(sent) == 0
    assert ledger["published"][0]["settlement_status"] == "PENDING"

    completed = runner.settle_ledger(
        ledger, mappings, FakeAdapter(True), token="token", chat_id="@channel",
        now=datetime(2026, 12, 9, 21, 0, tzinfo=timezone.utc),
    )
    assert completed["result_messages_sent"] == 1
    assert ledger["published"][0]["result_notified"] is True
    assert "Result: WON" in sent[0]
    assert sent[0].count("Final score: 2-1") == 3

    again = runner.settle_ledger(
        ledger, mappings, FakeAdapter(True), token="token", chat_id="@channel",
        now=datetime(2026, 12, 9, 22, 0, tzinfo=timezone.utc),
    )
    assert again["result_messages_sent"] == 0
    assert len(sent) == 1


def test_successful_result_receipt_is_saved_before_a_later_telegram_failure(tmp_path, monkeypatch):
    ledger_path = tmp_path / "ledger.json"
    monkeypatch.setenv("TELEGRAM_PUBLISHED_LEDGER", str(ledger_path))

    class CompletedAdapter:
        def fetch_scores(self, *, sport_key, days_from):
            return {"events": [{
                "id": f"event-{i}",
                "commence_time": "2026-12-09T18:00:00Z",
                "home_team": "Alpha FC",
                "away_team": "Beta FC",
                "completed": True,
                "scores": [{"name": "Alpha FC", "score": "2"}, {"name": "Beta FC", "score": "1"}],
            } for i in range(1, 4)]}

    def make_entry(number):
        slip = {
            "slip_number": number,
            "combined_odds": 3.0,
            "legs": [_leg(f"event-{i}", "Alpha FC") for i in range(1, 4)],
        }
        return {"fingerprint": f"fingerprint-{number}", "slip": slip,
                "result_notified": False, "leg_results": []}

    ledger = {"version": 1, "published": [make_entry(1), make_entry(2)]}
    sent = []

    def fail_second_send(token, chat, message):
        if len(sent) == 1:
            raise RuntimeError("simulated Telegram failure")
        sent.append(message)
        return 701

    monkeypatch.setattr(runner, "_send", fail_second_send)
    with pytest.raises(RuntimeError, match="simulated Telegram failure"):
        runner.settle_ledger(
            ledger,
            [{"competition_id": "eng_premier_league", "provider_sport_key": "soccer_epl"}],
            CompletedAdapter(), token="token", chat_id="@channel",
            now=datetime(2026, 12, 9, 21, 0, tzinfo=timezone.utc),
        )

    saved = json.loads(ledger_path.read_text())
    assert saved["published"][0]["result_notified"] is True
    assert saved["published"][1]["result_notified"] is False
    assert len(sent) == 1

    monkeypatch.setattr(runner, "_send", lambda token, chat, message: sent.append(message) or 702)
    report = runner.settle_ledger(
        saved,
        [{"competition_id": "eng_premier_league", "provider_sport_key": "soccer_epl"}],
        CompletedAdapter(), token="token", chat_id="@channel",
        now=datetime(2026, 12, 9, 21, 30, tzinfo=timezone.utc),
    )
    assert report["result_messages_sent"] == 1
    assert len(sent) == 2
    assert saved["published"][1]["result_notified"] is True


def test_future_fixtures_do_not_trigger_score_api_requests(tmp_path, monkeypatch):
    monkeypatch.setenv("TELEGRAM_PUBLISHED_LEDGER", str(tmp_path / "ledger.json"))

    class NoCallAdapter:
        def fetch_scores(self, **kwargs):
            raise AssertionError("Scores should not be requested before the expected finish window.")

    slip = {
        "slip_number": 10,
        "legs": [_leg(f"future-{i}", "Alpha FC") for i in range(1, 4)],
    }
    for leg in slip["legs"]:
        leg["kickoff"] = "2026-12-10T18:00:00Z"
    ledger = {"version": 1, "published": [{"slip": slip, "result_notified": False}]}
    report = runner.settle_ledger(
        ledger,
        [{"competition_id": "eng_premier_league", "provider_sport_key": "soccer_epl"}],
        NoCallAdapter(), token="token", chat_id="@channel",
        now=datetime(2026, 12, 9, 20, 0, tzinfo=timezone.utc),
    )
    assert report["score_sport_requests"] == 0
    assert report["result_messages_sent"] == 0


def test_unsupported_market_becomes_visible_final_review_not_false_loss():
    result = settle_leg(_leg("unknown", "Special Pick", "special_market"), (2, 1))
    assert result["status"] == "REVIEW"
    assert result["final_score_confirmed"] is True
    assert result["home_score"] == 2
    assert summarize_slip([
        {"status": "WON"},
        result,
        {"status": "WON"},
    ]) == "REVIEW"


def test_unverified_slip_gets_manual_review_notice_after_72_hours(tmp_path, monkeypatch):
    monkeypatch.setenv("TELEGRAM_PUBLISHED_LEDGER", str(tmp_path / "ledger.json"))
    sent = []
    monkeypatch.setattr(runner, "_send", lambda token, chat, message: sent.append(message) or 808)

    class NoFeedAdapter:
        def fetch_scores(self, **kwargs):
            raise AssertionError("No mapping exists, so no score request should be made.")

    slip = {
        "slip_number": 11,
        "combined_odds": 2.8,
        "legs": [_leg(f"old-{i}", "Alpha FC") for i in range(1, 4)],
    }
    for leg in slip["legs"]:
        leg["kickoff"] = "2026-12-01T18:00:00Z"
    ledger = {"version": 1, "published": [{"slip": slip, "result_notified": False}]}
    report = runner.settle_ledger(
        ledger, [], NoFeedAdapter(), token="token", chat_id="@channel",
        now=datetime(2026, 12, 9, 20, 0, tzinfo=timezone.utc),
    )
    assert report["result_messages_sent"] == 1
    assert "Result: REVIEW" in sent[0]
    assert "manual verification is required" in sent[0]



def test_main_writes_failure_report_when_telegram_delivery_fails(tmp_path, monkeypatch):
    report_path = tmp_path / "results-report.json"
    monkeypatch.setenv("TELEGRAM_PUBLISHED_LEDGER", str(tmp_path / "ledger.json"))
    monkeypatch.setenv("TELEGRAM_RESULTS_REPORT", str(report_path))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "@test-channel")
    monkeypatch.setenv("THE_ODDS_API_KEY", "test-api-key")
    monkeypatch.setenv("THE_ODDS_API_MAPPINGS", "[]")
    monkeypatch.setattr(runner, "_load_ledger", lambda path: {"version": 1, "published": []})
    monkeypatch.setattr(runner, "TheOddsApi", lambda api_key: object())

    def fail_delivery(*args, **kwargs):
        raise RuntimeError("Telegram rejected the message (HTTP 429).")

    monkeypatch.setattr(runner, "settle_ledger", fail_delivery)
    with pytest.raises(RuntimeError, match="HTTP 429"):
        runner.main()

    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["status"] == "failed"
    assert report["result_messages_sent"] == 0
    assert "HTTP 429" in report["message"]
