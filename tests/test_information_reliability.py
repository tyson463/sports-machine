from datetime import datetime, timezone

from information_reliability import score_information


NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


def item(status="verified", **overrides):
    value = {
        "name": "fixture",
        "status": status,
        "source": "official_feed",
        "observed_at": "2026-12-08T11:00:00Z",
        "max_age_hours": 3,
        "weight": 1,
    }
    value.update(overrides)
    return value


def test_fresh_sourced_evidence_is_verified():
    result = score_information([item()], now=NOW)
    assert result["score"] == 100
    assert result["classification"] == "HIGH"
    assert result["verified"] == ["fixture"]


def test_verified_claim_without_provenance_is_downgraded():
    result = score_information([item(source="", observed_at=None)], now=NOW)
    assert result["score"] == 50
    assert result["classification"] == "LOW"
    assert result["unconfirmed"] == ["fixture"]


def test_stale_evidence_is_not_counted_as_verified():
    result = score_information(
        [item(observed_at="2026-12-07T00:00:00Z", max_age_hours=2)],
        now=NOW,
    )
    assert result["score"] == 0
    assert result["missing"] == ["fixture"]
    assert any("stale" in flag for flag in result["flags"])


def test_unknown_and_missing_evidence_reduce_score():
    result = score_information(
        [item(), item("missing", name="lineup"), item("unconfirmed", name="injury")],
        now=NOW,
    )
    assert result["score"] == 50
    assert result["classification"] == "LOW"


def test_naive_timestamp_cannot_be_verified():
    result = score_information([item(observed_at="2026-12-08T11:00:00")], now=NOW)
    assert result["score"] == 50
    assert result["unconfirmed"] == ["fixture"]


def test_empty_evidence_is_unknown_not_high_confidence():
    result = score_information([], now=NOW)
    assert result["classification"] == "UNKNOWN"
    assert result["score"] == 0


def test_malformed_evidence_cannot_be_ignored_to_inflate_score():
    result = score_information([item(), None], now=NOW)
    assert result["score"] == 50
    assert result["classification"] == "LOW"
    assert "item_1" in result["missing"]


def test_non_finite_weight_or_freshness_is_counted_as_missing():
    result = score_information(
        [item(), item(name="bad_weight", weight=float("nan"))], now=NOW
    )
    assert result["score"] == 50
    assert "bad_weight" in result["missing"]
