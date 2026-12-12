"""Conservative, shared fixture identity normalisation.

Only formatting differences are normalised. Team aliases such as "Man Utd"
and "Manchester United" require explicit, reviewed alias data and are not
guessed here.
"""
import re
import unicodedata
from datetime import date, datetime


def normalise_team_name(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Team name must be a non-empty string")
    folded = unicodedata.normalize("NFKD", value.strip().casefold())
    without_marks = "".join(
        char for char in folded if not unicodedata.combining(char)
    )
    return " ".join(re.sub(r"[^a-z0-9]+", " ", without_marks).split())


def normalise_match_date(value):
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Match date must be a non-empty date value")
    raw = value.strip()
    try:
        return date.fromisoformat(raw[:10]).isoformat()
    except ValueError:
        pass
    for fmt in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            continue
    raise ValueError(f"Unsupported match date: {value!r}")


def fixture_identity(match_date, home, away):
    """Return a stable (ISO date, normalised home, normalised away) key."""
    home_key = normalise_team_name(home)
    away_key = normalise_team_name(away)
    if home_key == away_key:
        raise ValueError("Home and away teams must be different")
    return (normalise_match_date(match_date), home_key, away_key)
