
from datetime import datetime, timezone

from elo import build_elo_ratings
from match_engine import analyze_match as build_match_report
from predictor import predict_match


def _parse_kickoff(value, field_name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a valid ISO 8601 timestamp")

    try:
        parsed = datetime.fromisoformat(
            value.strip().replace("Z", "+00:00")
        )
    except ValueError:
        raise ValueError(f"Invalid {field_name}")

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field_name} must include a timezone")

    return parsed.astimezone(timezone.utc)


def _prepare_history(matches, target_kickoff):
    if not isinstance(matches, list):
        raise ValueError("matches must be a list")

    history = []

    for index, match in enumerate(matches):
        if not isinstance(match, dict):
            raise ValueError(f"Match at index {index} must be an object")

        if match.get("status") != "completed":
            continue

        match_kickoff = _parse_kickoff(
            match.get("kickoff"),
            f"matches[{index}].kickoff"
        )

        # Never allow a result from the target date or future
        # to influence the prediction.
        if match_kickoff >= target_kickoff:
            continue

        home_team = match.get("home_team")
        away_team = match.get("away_team")

        if not isinstance(home_team, str) or not home_team.strip():
            raise ValueError(f"Invalid home team in match {index}")

        if not isinstance(away_team, str) or not away_team.strip():
            raise ValueError(f"Invalid away team in match {index}")

        if home_team.strip().lower() == away_team.strip().lower():
            raise ValueError(f"Match {index} contains identical teams")

        home_goals = match.get("home_goals")
        away_goals = match.get("away_goals")

        if (
            isinstance(home_goals, bool)
            or not isinstance(home_goals, int)
            or home_goals < 0
        ):
            raise ValueError(f"Invalid home goals in match {index}")

        if (
            isinstance(away_goals, bool)
            or not isinstance(away_goals, int)
            or away_goals < 0
        ):
            raise ValueError(f"Invalid away goals in match {index}")

        clean_match = dict(match)
        clean_match["kickoff"] = match_kickoff.isoformat()

        history.append((match_kickoff, clean_match))

    history.sort(key=lambda item: item[0])

    return [match for _, match in history]


def analyze_football_fixture(
    home_team,
    away_team,
    kickoff,
    matches,
    home_players=None,
    away_players=None
):
    """
    Analyse a football fixture using historical results,
    Elo ratings, match intelligence and prediction probabilities.

    Only completed matches before the target kickoff are used.
    Squad information is optional and never invented.
    """

    if not isinstance(home_team, str) or not home_team.strip():
        raise ValueError("home_team is required")

    if not isinstance(away_team, str) or not away_team.strip():
        raise ValueError("away_team is required")

    if home_team.strip().lower() == away_team.strip().lower():
        raise ValueError("Home and away teams must be different")

    target_kickoff = _parse_kickoff(kickoff, "kickoff")

    history = _prepare_history(matches, target_kickoff)

    if home_players is not None and not isinstance(home_players, list):
        raise ValueError("home_players must be a list or null")

    if away_players is not None and not isinstance(away_players, list):
        raise ValueError("away_players must be a list or null")

    squad_data_available = (
        home_players is not None and away_players is not None
    )

    # Calculate ratings exclusively from eligible historical matches.
    team_ratings = build_elo_ratings(history)

    # The match engine requires player lists. Empty lists are supplied
    # internally when squad information is unavailable.
    report = build_match_report(
        matches=history,
        home_team=home_team.strip(),
        away_team=away_team.strip(),
        kickoff=target_kickoff.isoformat(),
        team_ratings=team_ratings,
        home_players=home_players or [],
        away_players=away_players or []
    )

    # Do not let missing squad information count as real evidence.
    if not squad_data_available:
        report["squad_comparison"] = None

    prediction = predict_match(report)

    return {
        "status": "analysis_complete",
        "historical_matches_used": len(history),
        "squad_data_available": squad_data_available,
        "match_report": report,
        "prediction": prediction
              }
                      
