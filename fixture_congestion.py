from datetime import datetime, timedelta, timezone


def _clean_name(name):
    if not isinstance(name, str):
        return None
    cleaned = " ".join(name.strip().lower().split())
    return cleaned or None


def parse_kickoff(value):
    """Parse a timezone-aware ISO kickoff timestamp."""
    if not isinstance(value, str):
        raise ValueError("Kickoff must be a string")

    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("Invalid kickoff timestamp")

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Kickoff must include a timezone")

    return parsed.astimezone(timezone.utc)


def analyze_fixture_congestion(matches, team, target_kickoff):
    """
    Measure recent fixture workload before a target match.
    Only completed matches before the target are counted.
    """
    team_key = _clean_name(team)
    if team_key is None:
        raise ValueError("Team name cannot be empty")

    target = parse_kickoff(target_kickoff)
    recent_matches = []

    for match in matches:
        if match.get("status") != "completed":
            continue

        if team_key not in (
            _clean_name(match.get("home_team")),
            _clean_name(match.get("away_team"))
        ):
            continue

        kickoff = parse_kickoff(match["kickoff"])

        if kickoff < target:
            recent_matches.append(kickoff)

    recent_matches.sort()

    if not recent_matches:
        return {
            "team": team,
            "matches_previous_7_days": 0,
            "days_since_last_match": None,
            "short_rest": False
        }

    last_match = recent_matches[-1]
    rest = (target - last_match).total_seconds() / 86400

    seven_days_ago = target - timedelta(days=7)

    matches_last_seven_days = sum(
        kickoff >= seven_days_ago
        for kickoff in recent_matches
    )

    return {
        "team": team,
        "matches_previous_7_days": matches_last_seven_days,
        "days_since_last_match": round(rest, 2),
        "short_rest": rest < 4
    }
