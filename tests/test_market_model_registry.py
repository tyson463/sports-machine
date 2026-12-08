from market_model_registry import VALIDATED_MARKET_MODELS, get_validated_market_model


def test_empty_registry_does_not_claim_any_market_model_is_validated():
    assert VALIDATED_MARKET_MODELS == {}
    assert get_validated_market_model(
        "football-1x2-v1", "football", "eng_premier_league", "1x2"
    ) is None


def test_registry_requires_exact_market_scope_and_validation_evidence(monkeypatch):
    record = {
        "model_version": "nba-moneyline-v1",
        "sport": "basketball",
        "competition_id": "nba",
        "market": "moneyline",
        "status": "validated",
        "validation_report_id": "report-123",
        "sample_size": 250,
        "validated_at": "2026-12-08T12:00:00Z",
    }
    monkeypatch.setitem(VALIDATED_MARKET_MODELS, "nba-moneyline-v1", record)
    assert get_validated_market_model(
        "nba-moneyline-v1", "basketball", "nba", "moneyline"
    ) == record
    assert get_validated_market_model(
        "nba-moneyline-v1", "basketball", "wnba", "moneyline"
    ) is None
    assert get_validated_market_model(
        "nba-moneyline-v1", "basketball", "nba", "spread"
    ) is None


def test_registry_rejects_missing_or_naive_validation_evidence(monkeypatch):
    record = {
        "model_version": "nba-moneyline-v1",
        "sport": "basketball",
        "competition_id": "nba",
        "market": "moneyline",
        "status": "validated",
        "validation_report_id": "report-123",
        "sample_size": 250,
        "validated_at": "2026-12-08T12:00:00",
    }
    monkeypatch.setitem(VALIDATED_MARKET_MODELS, "nba-moneyline-v1", record)
    assert get_validated_market_model(
        "nba-moneyline-v1", "basketball", "nba", "moneyline"
    ) is None


def test_registry_rejects_record_with_mismatched_version_key(monkeypatch):
    record = {
        "model_version": "different-version",
        "sport": "basketball",
        "competition_id": "nba",
        "market": "moneyline",
        "status": "validated",
        "validation_report_id": "report-123",
        "sample_size": 250,
        "validated_at": "2026-12-08T12:00:00Z",
    }
    monkeypatch.setitem(VALIDATED_MARKET_MODELS, "nba-moneyline-v1", record)
    assert get_validated_market_model(
        "nba-moneyline-v1", "basketball", "nba", "moneyline"
    ) is None
