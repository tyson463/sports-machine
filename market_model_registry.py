"""Trusted registry of market models that have passed validation.

Entries are exact sport/competition/market approvals backed by a durable,
chronological, odds-free validation artifact. Approval never generalizes to
other competitions or market families.
"""
from copy import deepcopy
from datetime import datetime

# Validation artifact: production-independent-validation, GitHub artifact
# 17314130599 (2026-12-19). Evaluation used strict chronological walk-forward,
# no bookmaker odds, and paired 95% bootstrap confidence intervals.
# Only scopes with a positive lower confidence bound for log-loss improvement
# are approved. This artifact supports 1X2 only for five named football
# competitions and moneyline only for three named no-draw sports; it does not
# validate double chance, spreads, or totals.
_VALIDATION_REPORT_ID = "production-independent-validation-artifact-17314130599"
_VALIDATED_AT = "2026-12-19T14:00:00Z"
_EXPANDED_VALIDATION_REPORT_ID = "production-independent-validation-artifact-17317851274"
_EXPANDED_VALIDATED_AT = "2026-12-19T15:56:01Z"

VALIDATED_MARKET_MODELS = {
    "independent_elo_v1:football:eng_premier_league:1x2": {
        "model_version": "independent_elo_v1",
        "sport": "football",
        "competition_id": "eng_premier_league",
        "market": "1x2",
        "status": "validated",
        "validation_report_id": _EXPANDED_VALIDATION_REPORT_ID,
        "sample_size": 308,
        "validated_at": _EXPANDED_VALIDATED_AT,
        "validation_method": "strict_chronological_walk_forward",
        "metric": "paired_log_loss_improvement_95ci",
        "improvement": 0.019442,
        "confidence_interval_95": [0.001599, 0.037846],
        "odds_used": False,
    },
    "independent_elo_v1:football:eng_championship:1x2": {
        "model_version": "independent_elo_v1",
        "sport": "football",
        "competition_id": "eng_championship",
        "market": "1x2",
        "status": "validated",
        "validation_report_id": _EXPANDED_VALIDATION_REPORT_ID,
        "sample_size": 475,
        "validated_at": _EXPANDED_VALIDATED_AT,
        "validation_method": "strict_chronological_walk_forward",
        "metric": "paired_log_loss_improvement_95ci",
        "improvement": 0.020181,
        "confidence_interval_95": [0.002316, 0.0379],
        "odds_used": False,
    },
    "independent_elo_v1:football:ger_bundesliga:1x2": {
        "model_version": "independent_elo_v1",
        "sport": "football",
        "competition_id": "ger_bundesliga",
        "market": "1x2",
        "status": "validated",
        "validation_report_id": _EXPANDED_VALIDATION_REPORT_ID,
        "sample_size": 239,
        "validated_at": _EXPANDED_VALIDATED_AT,
        "validation_method": "strict_chronological_walk_forward",
        "metric": "paired_log_loss_improvement_95ci",
        "improvement": 0.029804,
        "confidence_interval_95": [0.000072, 0.060475],
        "odds_used": False,
    },
    "independent_elo_v1:football:ita_serie_a:1x2": {
        "model_version": "independent_elo_v1",
        "sport": "football",
        "competition_id": "ita_serie_a",
        "market": "1x2",
        "status": "validated",
        "validation_report_id": _EXPANDED_VALIDATION_REPORT_ID,
        "sample_size": 321,
        "validated_at": _EXPANDED_VALIDATED_AT,
        "validation_method": "strict_chronological_walk_forward",
        "metric": "paired_log_loss_improvement_95ci",
        "improvement": 0.062645,
        "confidence_interval_95": [0.041693, 0.083589],
        "odds_used": False,
    },
    "independent_elo_v1:football:sco_premiership:1x2": {
        "model_version": "independent_elo_v1",
        "sport": "football",
        "competition_id": "sco_premiership",
        "market": "1x2",
        "status": "validated",
        "validation_report_id": _EXPANDED_VALIDATION_REPORT_ID,
        "sample_size": 198,
        "validated_at": _EXPANDED_VALIDATED_AT,
        "validation_method": "strict_chronological_walk_forward",
        "metric": "paired_log_loss_improvement_95ci",
        "improvement": 0.050921,
        "confidence_interval_95": [0.002412, 0.094883],
        "odds_used": False,
    },
    "independent_elo_v1:basketball:nba:moneyline": {
        "model_version": "independent_elo_v1",
        "sport": "basketball",
        "competition_id": "nba",
        "market": "moneyline",
        "status": "validated",
        "validation_report_id": _VALIDATION_REPORT_ID,
        "sample_size": 369,
        "validated_at": _VALIDATED_AT,
        "validation_method": "strict_chronological_walk_forward",
        "metric": "paired_log_loss_improvement_95ci",
        "improvement": 0.048770,
        "confidence_interval_95": [0.023452, 0.074283],
        "odds_used": False,
    },
    "independent_elo_v1:american_football:nfl:moneyline": {
        "model_version": "independent_elo_v1",
        "sport": "american_football",
        "competition_id": "nfl",
        "market": "moneyline",
        "status": "validated",
        "validation_report_id": _VALIDATION_REPORT_ID,
        "sample_size": 172,
        "validated_at": _VALIDATED_AT,
        "validation_method": "strict_chronological_walk_forward",
        "metric": "paired_log_loss_improvement_95ci",
        "improvement": 0.066698,
        "confidence_interval_95": [0.040657, 0.091205],
        "odds_used": False,
    },
    "independent_elo_v1:basketball:wnba:moneyline": {
        "model_version": "independent_elo_v1",
        "sport": "basketball",
        "competition_id": "wnba",
        "market": "moneyline",
        "status": "validated",
        "validation_report_id": _VALIDATION_REPORT_ID,
        "sample_size": 191,
        "validated_at": _VALIDATED_AT,
        "validation_method": "strict_chronological_walk_forward",
        "metric": "paired_log_loss_improvement_95ci",
        "improvement": 0.072487,
        "confidence_interval_95": [0.034072, 0.104921],
        "odds_used": False,
    },
    "independent_elo_v1:football:esp_la_liga:1x2": {
        "model_version": "independent_elo_v1",
        "sport": "football",
        "competition_id": "esp_la_liga",
        "market": "1x2",
        "status": "validated",
        "validation_report_id": _VALIDATION_REPORT_ID,
        "sample_size": 113,
        "validated_at": _VALIDATED_AT,
        "validation_method": "strict_chronological_walk_forward",
        "metric": "paired_log_loss_improvement_95ci",
        "improvement": 0.051125,
        "confidence_interval_95": [0.015826, 0.085919],
        "odds_used": False,
    },
    "independent_elo_v1:football:ned_eredivisie:1x2": {
        "model_version": "independent_elo_v1",
        "sport": "football",
        "competition_id": "ned_eredivisie",
        "market": "1x2",
        "status": "validated",
        "validation_report_id": _VALIDATION_REPORT_ID,
        "sample_size": 97,
        "validated_at": _VALIDATED_AT,
        "validation_method": "strict_chronological_walk_forward",
        "metric": "paired_log_loss_improvement_95ci",
        "improvement": 0.056377,
        "confidence_interval_95": [0.018401, 0.093388],
        "odds_used": False,
    },
    "independent_elo_v1:football:por_primeira_liga:1x2": {
        "model_version": "independent_elo_v1",
        "sport": "football",
        "competition_id": "por_primeira_liga",
        "market": "1x2",
        "status": "validated",
        "validation_report_id": _VALIDATION_REPORT_ID,
        "sample_size": 79,
        "validated_at": _VALIDATED_AT,
        "validation_method": "strict_chronological_walk_forward",
        "metric": "paired_log_loss_improvement_95ci",
        "improvement": 0.052764,
        "confidence_interval_95": [0.014828, 0.083533],
        "odds_used": False,
    },
    "independent_elo_v1:football:sau_pro_league:1x2": {
        "model_version": "independent_elo_v1",
        "sport": "football",
        "competition_id": "sau_pro_league",
        "market": "1x2",
        "status": "validated",
        "validation_report_id": _VALIDATION_REPORT_ID,
        "sample_size": 96,
        "validated_at": _VALIDATED_AT,
        "validation_method": "strict_chronological_walk_forward",
        "metric": "paired_log_loss_improvement_95ci",
        "improvement": 0.058403,
        "confidence_interval_95": [0.027911, 0.090911],
        "odds_used": False,
    },
    "independent_elo_v1:football:sco_premiership:1x2": {
        "model_version": "independent_elo_v1",
        "sport": "football",
        "competition_id": "sco_premiership",
        "market": "1x2",
        "status": "validated",
        "validation_report_id": _VALIDATION_REPORT_ID,
        "sample_size": 74,
        "validated_at": _VALIDATED_AT,
        "validation_method": "strict_chronological_walk_forward",
        "metric": "paired_log_loss_improvement_95ci",
        "improvement": 0.039709,
        "confidence_interval_95": [0.004638, 0.073374],
        "odds_used": False,
    },
}


def get_validated_market_model(model_version, sport, competition_id, market):
    """Return a validated model record only for an exact registered scope."""
    if not isinstance(model_version, str) or not model_version.strip():
        return None
    if not all(isinstance(value, str) and value.strip() for value in (
        sport, competition_id, market
    )):
        return None
    key = ":".join((
        model_version.strip(), sport.strip().lower(),
        competition_id.strip().lower(), market.strip().lower(),
    ))
    record = VALIDATED_MARKET_MODELS.get(key)
    if not isinstance(record, dict):
        # Legacy single-scope keys remain supported for explicitly registered
        # records, but they must still carry the same validation evidence.
        record = VALIDATED_MARKET_MODELS.get(model_version.strip())
    if not isinstance(record, dict):
        return None
    if (
        record.get("model_version") != model_version.strip()
        or record.get("status") != "validated"
        or record.get("sport") != sport.strip().lower()
        or record.get("competition_id") != competition_id.strip().lower()
        or record.get("market") != market.strip().lower()
    ):
        return None
    report_id = record.get("validation_report_id")
    sample_size = record.get("sample_size")
    validated_at = record.get("validated_at")
    if not isinstance(report_id, str) or not report_id.strip():
        return None
    if not isinstance(sample_size, int) or isinstance(sample_size, bool) or sample_size < 1:
        return None
    if not isinstance(validated_at, str) or not validated_at.strip():
        return None
    try:
        parsed = datetime.fromisoformat(validated_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    ci = record.get("confidence_interval_95")
    if (
        not isinstance(ci, list) or len(ci) != 2
        or not all(isinstance(value, (int, float)) for value in ci)
        or ci[0] <= 0
    ):
        return None
    if record.get("odds_used") is not False:
        return None
    return deepcopy(record)
