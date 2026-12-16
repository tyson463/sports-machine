"""Stable cross-bookmaker fixture identity for joining independent odds feeds."""
from datetime import datetime
import hashlib
import re
import unicodedata


def _team_key(value):
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    tokens = re.sub(r"[^a-z0-9]+", " ", text).split()
    prefixes = {"fc", "afc", "cf", "sc", "sv", "hc", "bk", "bc", "club"}
    suffixes = {"fc", "cf", "sc", "afc", "club", "football"}
    while tokens and tokens[0] in prefixes:
        tokens.pop(0)
    while tokens and tokens[-1] in suffixes:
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
        "inter milano": "inter",
        "frosinone calcio": "frosinone",
        "lazio rome": "lazio",
        "us lecce": "lecce",
        "as roma": "roma",
        "juventus turin": "juventus",
        "bayern munchen": "bayern munich",
        "los angeles lakers": "la lakers",
        "los angeles clippers": "la clippers",
        "new york knicks": "ny knicks",
        "new york rangers": "ny rangers",
        "new jersey devils": "nj devils",
        "tampa bay lightning": "tb lightning",
        "golden state warriors": "gs warriors",
        "oklahoma city thunder": "okc thunder",
        "phoenix suns": "phx suns",
        "san antonio spurs": "sa spurs",
        # MoviOdds uses short NBA labels while TheRundown uses full team names.
        "bos celtics": "boston celtics",
        "bkn nets": "brooklyn nets",
        "cha hornets": "charlotte hornets",
        "chi bulls": "chicago bulls",
        "cle cavaliers": "cleveland cavaliers",
        "dal mavericks": "dallas mavericks",
        "den nuggets": "denver nuggets",
        "det pistons": "detroit pistons",
        "gs warriors": "golden state warriors",
        "hou rockets": "houston rockets",
        "ind pacers": "indiana pacers",
        "mem grizzlies": "memphis grizzlies",
        "mia heat": "miami heat",
        "mil bucks": "milwaukee bucks",
        "min timberwolves": "minnesota timberwolves",
        "no pelicans": "new orleans pelicans",
        "ny knicks": "new york knicks",
        "okc thunder": "oklahoma city thunder",
        "orl magic": "orlando magic",
        "phx suns": "phoenix suns",
        "por trail blazers": "portland trail blazers",
        "sac kings": "sacramento kings",
        "sa spurs": "san antonio spurs",
        "tor raptors": "toronto raptors",
        "uta jazz": "utah jazz",
        "was wizards": "washington wizards",
        # MoviOdds uses abbreviated NHL city/team labels.
        "ana ducks": "anaheim ducks",
        "col avalanche": "colorado avalanche",
        "dal stars": "dallas stars",
        "ny islanders": "new york islanders",
        "ny rangers": "new york rangers",
        "phi flyers": "philadelphia flyers",
        "sj sharks": "san jose sharks",
        "van canucks": "vancouver canucks",
        "vgs golden knights": "vegas golden knights",
        "vgk golden knights": "vegas golden knights",
        "was capitals": "washington capitals",
    }
    return aliases.get(key, key)


def canonical_event_id(sport, competition_id, participant_a, participant_b, start_time):
    """Create a deterministic event ID shared by feeds for the same fixture.

    Team-sport kickoff is rounded to a one-hour UTC bucket. Tennis player
    order is ignored and kickoff uses a 24-hour bucket because provider start
    estimates can differ substantially for scheduled matches.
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
    bucket_seconds = 24 * 3600 if normalized_sport == "tennis" else 3600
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
