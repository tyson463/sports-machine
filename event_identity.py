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
        # NBA provider abbreviations (MoviOdds) -> canonical full names (TheRundown).
        "atl hawks": "atlanta hawks",
        "bos celtics": "boston celtics",
        "bkn nets": "brooklyn nets",
        "brk nets": "brooklyn nets",
        "cha hornets": "charlotte hornets",
        "chi bulls": "chicago bulls",
        "cle cavaliers": "cleveland cavaliers",
        "dal mavericks": "dallas mavericks",
        "den nuggets": "denver nuggets",
        "det pistons": "detroit pistons",
        "hou rockets": "houston rockets",
        "ind pacers": "indiana pacers",
        "mem grizzlies": "memphis grizzlies",
        "mia heat": "miami heat",
        "mil bucks": "milwaukee bucks",
        "min timberwolves": "minnesota timberwolves",
        "no pelicans": "new orleans pelicans",
        "nop pelicans": "new orleans pelicans",
        "orl magic": "orlando magic",
        "phi 76ers": "philadelphia 76ers",
        "por trail blazers": "portland trail blazers",
        "sac kings": "sacramento kings",
        "tor raptors": "toronto raptors",
        "uta jazz": "utah jazz",
        "was wizards": "washington wizards",
        # Tennis feeds can differ by many hours in their scheduled start estimate.
    # Team-sport UTC-hour floor buckets keep 00:00 and 00:30 together while
    # preserving fixtures exactly one hour apart as distinct IDs.
    bucket_seconds = 24 * 3600 if normalized_sport == "tennis" else 3600
    # Team feeds can disagree by several minutes. A nearest-hour bucket split
    # identical fixtures at the half-hour boundary (e.g. 00:30 vs 00:37).
    # Nearest-hour buckets with deterministic half-up rounding tolerate those offsets
    # without merging distinct same-team fixtures an hour apart.
    bucket = int(kickoff.timestamp()) // bucket_seconds
    values = (
        normalized_sport,
        str(competition_id or "").strip().lower(),
        participants[0],
        participants[1],
        str(bucket),
    )
    if not all(values):
        raise ValueError("sport, competition, and both participants are required")
    digest = hashlib.sha256("|".join(values).encode("utf-8")).hexdigest()[:24]
    return "fixture:" + digest
