import pytest

from fixture_identity import fixture_identity, normalise_team_name, normalise_match_date


def test_team_identity_ignores_case_accents_punctuation_and_spacing():
    assert normalise_team_name("  Atlético  de-Madrid ") == "atletico de madrid"
    assert normalise_team_name("ATLETICO DE MADRID") == "atletico de madrid"


def test_fixture_identity_uses_iso_date_and_normalised_team_names():
    assert fixture_identity("11/12/2026", "Atlético Madrid", "Real Madrid") == (
        "2026-12-11", "atletico madrid", "real madrid"
    )


def test_fixture_identity_preserves_home_away_order():
    assert fixture_identity("2026-12-11", "A", "B") != fixture_identity(
        "2026-12-11", "B", "A"
    )


def test_invalid_date_and_same_team_are_rejected():
    with pytest.raises(ValueError):
        normalise_match_date("not a date")
    with pytest.raises(ValueError):
        fixture_identity("2026-12-11", "Same FC", "same fc")


def test_aliases_are_not_guessed():
    assert fixture_identity("2026-12-11", "Man Utd", "Chelsea") != (
        "2026-12-11", "manchester united", "chelsea"
    )
