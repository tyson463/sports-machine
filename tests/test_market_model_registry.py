from market_model_registry import VALIDATED_MARKET_MODELS, get_validated_market_model


def test_only_reported_validation_scopes_are_approved():
    assert len(VALIDATED_MARKET_MODELS) == 11
    assert get_validated_market_model(
        "independent_elo_v1", "basketball", "nba", "moneyline"
    )["sample_size"] == 369
    nfl = get_validated_market_model(
        "independent_elo_v1", "american_football", "nfl", "moneyline"
    )
    assert nfl["sample_size"] == 227
    assert nfl["confidence_interval_95"][0] == 0.039035
    wnba = get_validated_market_model(
        "independent_elo_v1", "basketball", "wnba", "moneyline"
    )
    assert wnba["sample_size"] == 329
    assert wnba["confidence_interval_95"][0] == 0.058241
    assert get_validated_market_model(
        "independent_elo_v1", "football", "esp_la_liga", "1x2"
    )["sample_size"] == 113
    assert get_validated_market_model(
        "independent_elo_v1", "football", "ned_eredivisie", "1x2"
    )["sample_size"] == 97
    assert get_validated_market_model(
        "independent_elo_v1", "football", "por_primeira_liga", "1x2"
    )["sample_size"] == 79
    assert get_validated_market_model(
        "independent_elo_v1", "football", "sau_pro_league", "1x2"
    )["sample_size"] == 96
    assert get_validated_market_model(
        "independent_elo_v1", "football", "eng_premier_league", "1x2"
    )["sample_size"] == 308
    assert get_validated_market_model(
        "independent_elo_v1", "football", "eng_championship", "1x2"
    )["sample_size"] == 475
    assert get_validated_market_model(
        "independent_elo_v1", "football", "ger_bundesliga", "1x2"
    )["sample_size"] == 239
    assert get_validated_market_model(
        "independent_elo_v1", "football", "ita_serie_a", "1x2"
    )["sample_size"] == 321
    assert get_validated_market_model(
        "independent_elo_v1", "football", "sco_premiership", "1x2"
    )["sample_size"] == 198


def test_validation_does_not_generalize_to_unvalidated_markets_or_competitions():
    assert get_validated_market_model(
        "independent_elo_v1", "basketball", "nba", "spread"
    ) is None
    assert get_validated_market_model(
        "independent_elo_v1", "basketball", "ncaa_mens", "moneyline"
    ) is None
    assert get_validated_market_model(
        "independent_elo_v1", "football", "esp_la_liga", "1x2"
    ) is None
    assert get_validated_market_model(
        "independent_elo_v1", "football", "esp_la_liga", "double_chance"
    ) is None
    assert get_validated_market_model(
        "independent_elo_v1", "football", "fra_ligue_1", "1x2"
    ) is None


def test_registry_requires_exact_market_scope_and_validation_evidence(monkeypatch):
    record = {
        "model_version": "test_elo_v1",
        "sport": "basketball",
        "competition_id": "test_nba",
        "market": "moneyline",
        "status": "validated",
        "validation_report_id": "report-123",
        "sample_size": 250,
        "validated_at": "2026-12-08T12:00:00Z",
        "confidence_interval_95": [0.01, 0.05],
        "odds_used": False,
    }
    key = "test_elo_v1:basketball:test_nba:moneyline"
    monkeypatch.setitem(VALIDATED_MARKET_MODELS, key, record)
    assert get_validated_market_model(
        "test_elo_v1", "basketball", "test_nba", "moneyline"
    ) == record
    assert get_validated_market_model(
        "test_elo_v1", "basketball", "wnba", "moneyline"
    ) is None
    assert get_validated_market_model(
        "test_elo_v1", "basketball", "test_nba", "spread"
    ) is None


def test_registry_rejects_missing_or_naive_validation_evidence(monkeypatch):
    record = {
        "model_version": "test_elo_v1",
        "sport": "basketball",
        "competition_id": "test_nba",
        "market": "moneyline",
        "status": "validated",
        "validation_report_id": "report-123",
        "sample_size": 250,
        "validated_at": "2026-12-08T12:00:00",
        "confidence_interval_95": [0.01, 0.05],
        "odds_used": False,
    }
    key = "test_elo_v1:basketball:test_nba:moneyline"
    monkeypatch.setitem(VALIDATED_MARKET_MODELS, key, record)
    assert get_validated_market_model(
        "test_elo_v1", "basketball", "test_nba", "moneyline"
    ) is None


def test_registry_rejects_record_with_mismatched_version_key(monkeypatch):
    record = {
        "model_version": "different-version",
        "sport": "basketball",
        "competition_id": "test_nba",
        "market": "moneyline",
        "status": "validated",
        "validation_report_id": "report-123",
        "sample_size": 250,
        "validated_at": "2026-12-08T12:00:00Z",
        "confidence_interval_95": [0.01, 0.05],
        "odds_used": False,
    }
    monkeypatch.setitem(
        VALIDATED_MARKET_MODELS,
        "test_elo_v1:basketball:test_nba:moneyline",
        record,
    )
    assert get_validated_market_model(
        "test_elo_v1", "basketball", "test_nba", "moneyline"
    ) is None


def test_registry_rejects_non_positive_validation_confidence_bound(monkeypatch):
    record = {
        "model_version": "test_elo_v1",
        "sport": "basketball",
        "competition_id": "test_nba",
        "market": "moneyline",
        "status": "validated",
        "validation_report_id": "report-123",
        "sample_size": 250,
        "validated_at": "2026-12-08T12:00:00Z",
        "confidence_interval_95": [-0.01, 0.05],
        "odds_used": False,
    }
    monkeypatch.setitem(
        VALIDATED_MARKET_MODELS,
        "test_elo_v1:basketball:test_nba:moneyline",
        record,
    )
    assert get_validated_market_model(
        "test_elo_v1", "basketball", "test_nba", "moneyline"
    ) is None
