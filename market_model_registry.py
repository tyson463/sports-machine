"""Trusted registry of market models that have passed validation.

An empty registry is intentional. Client-supplied flags cannot promote a model
to validated status; entries must be added through a reviewed code change with
a durable validation report.
"""
from copy import deepcopy
from datetime import datetime

# No market-specific model has completed the required validation gate yet.
VALIDATED_MARKET_MODELS = {}


def get_validated_market_model(model_version, sport, competition_id, market):
    """Return a validated model record only for an exact registered scope."""
    if not isinstance(model_version, str) or not model_version.strip():
        return None
    if not all(isinstance(value, str) and value.strip() for value in (
        sport, competition_id, market
    )):
        return None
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
    return deepcopy(record)
