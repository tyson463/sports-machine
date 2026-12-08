from slip_builder import build_slips


def test_bad_day_blocks_slip_generation():
    assert build_slips([{"day_status": "BAD"}], "2026-12-08") == []


def test_unknown_day_blocks_slip_generation():
    assert build_slips([{"day_status": "UNKNOWN"}], "2026-12-08") == []


def test_legacy_rows_without_day_status_remain_compatible():
    assert build_slips([], "2026-12-08") == []
