"""Stable cross-bookmaker fixture identity for joining independent odds feeds."""
from datetime import datetime
import hashlib
import re
import unicodedata


def _team_key(value):
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    tokens = re.sub(r"[^a-z0-9]+", " ", text).split()
    while tokens and tokens[-1] in {"fc", "cf", "sc", "afc", "club", "football"}:
        tokens.pop()
    key = " ".join(tokens)
    aliases = {
        "manchester united": "man utd",
        "manchester city": "man city",
        "paris saint germain": "psg",
        "paris sg": "psg",
        "atletico madrid": "atletico",
        "atletico de madrid": "atletico",
        "internazionale": "inter",
        "inter milan": "inter",
        "juventus turin": "juventus",
    }
    return aliases.get(key, key)


def canonical_event_id(sport, competition_id, participant_a, participant_b, start_time):
    """Create a deterministic event ID shared by feeds for the same fixture.

    Team-sport kickoff is rounded to a 30-minute UTC bucket. Tennis player
    order is ignored and kickoff uses a six-hour bucket because match start
    estimates vary more between feeds.
    """
    if not isinstance(start_time, str) or not start_time.strip():
        raise ValueError("start_time must be a timezone-aware ISO timestamp")
    try:
        kickoff = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError("start_time must be a valid ISO timestamp") from error
    if kickoff.tzinfo is None or kickoff.utcoffset() is None:
        raise ValueError("start_time must include a timezone offset")
    normalized_sport = str(sport or "").strip().lower()
    participants = (_team_key(participant_a), _team_key(participant_b))
    if normalized_sport == "tennis":
        participants = tuple(sorted(participants))
    bucket_seconds = 6 * 3600 if normalized_sport == "tennis" else 1800
    values = (
        normalized_sport,
        str(competition_id or "").strip().lower(),
        participants[0],
        participants[1],
        str(round(kickoff.timestamp() / bucket_seconds)),
    )
    if not all(values):
        raise ValueError("sport, competition, and both participants are required")
    digest = hashlib.sha256("|".join(values).encode("utf-8")).hexdigest()[:24]
    return "fixture:" + digest
