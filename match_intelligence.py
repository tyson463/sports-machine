"""Evidence-only match intelligence signals.

Signals are diagnostics, not probability adjustments, betting gates, or claims of
causation. Historical features use completed same-competition matches strictly
before kickoff. External context is accepted only with source and pre-kickoff
observation time.
"""
from collections import defaultdict
from datetime import datetime, timezone
import math
import statistics

from event_identity import _team_key


HISTORY_SIGNAL_TYPES = {
    "opponent_quality_adjusted_performance",
    "home_away_split",
    "scoring_momentum",
    "defensive_deterioration",
    "performance_consistency",
    "head_to_head_matchup",
    "rest_advantage",
    "short_rest_fatigue",
}
CONTEXT_SIGNAL_TYPES = {
    "comeback_ability",
    "performance_vs_results",
    "squad_availability",
    "market_movement",
    "tactical_mismatch",
    "situational_motivation",
    "travel_fatigue",
}
CONTEXT_KEYS = {
    "comeback_ability": "comeback_ability",
    "performance_vs_results": "performance_vs_results",
    "squad_availability": "squad_availability",
    "market_movement": "market_movement",
    "tactical_mismatch": "tactical_mismatch",
    "situational_motivation": "situational_motivation",
    "travel_fatigue": "travel_fatigue",
}


def _parse_time(value):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamps must include a timezone")
    return parsed.astimezone(timezone.utc)


def _mean(values):
    return sum(values) / len(values) if values else None


def _elo_expected(a, b):
    return 1.0 / (1.0 + 10.0 ** (max(-12.0, min(12.0, (b - a) / 400.0))))


def _opponent_adjusted_residuals(clean_history):
    ratings = defaultdict(lambda: 1500.0)
    residuals = defaultdict(list)
    for start, home, away, score_home, score_away in history:
        home_key, away_key = _team_key(home), _team_key(away)
        if not home_key or not away_key or home_key == away_key:
            continue
        expected_home = _elo_expected(ratings[home_key], ratings[away_key])
        if score_home > score_away:
            actual_home = 1.0
        elif score_home < score_away:
            actual_home = 0.0
        else:
            actual_home = 0.5
        residuals[home_key].append((start, actual_home - expected_home))
        residuals[away_key].append((start, (1.0 - actual_home) - (1.0 - expected_home)))
        ratings[home_key] += 24.0 * (actual_home - expected_home)
        ratings[away_key] += 24.0 * ((1.0 - actual_home) - (1.0 - expected_home))
    return residuals


def _external_signals(context, kickoff):
    signals, statuses = [], {}
    if not isinstance(context, dict):
        context = {}
    for signal_type, key in CONTEXT_KEYS.items():
        item = context.get(key)
        if not isinstance(item, dict):
            statuses[signal_type] = "not_available"
            continue
        side = item.get("side")
        evidence = str(item.get("evidence") or "").strip()
        source = str(item.get("source") or "").strip()
        observed_at = item.get("observed_at")
        try:
            observed = _parse_time(observed_at)
        except (TypeError, ValueError):
            statuses[signal_type] = "rejected_missing_or_invalid_timestamp"
            continue
        if (
            side not in {"a", "b"} or not evidence or not source
            or item.get("verified") is not True or observed >= kickoff
        ):
            statuses[signal_type] = "rejected_unverified_or_not_pre_kickoff"
            continue
        signal = {
            "type": signal_type,
            "side": side,
            "evidence": evidence,
            "source": source,
            "observed_at": observed.isoformat(),
            "data_origin": "externally_supplied_pre_kickoff_context",
            "source_verified": True,
        }
        for field in ("sample_matches", "metric", "change", "availability_impact"):
            if item.get(field) is not None:
                signal[field] = item[field]
        signals.append(signal)
        statuses[signal_type] = "assessed"
    return signals, statuses


def build_match_intelligence(history, event, *, window=5, context=None):
    """Build multi-signal evidence without changing the underlying prediction."""
    kickoff = _parse_time(event["start_time"])
    sport = str(event.get("sport") or "").lower()
    names = {
        "a": str(event.get("participant_a") or event.get("home_or_player_a") or ""),
        "b": str(event.get("participant_b") or event.get("away_or_player_b") or ""),
    }
    keys = {side: _team_key(name) for side, name in names.items()}
    # Enforce the temporal boundary here as well as in the predictor. This
    # protects direct callers and prepared-history paths from future leakage.
    # Sorting also makes Elo residuals and rolling windows deterministic.
    clean_history = []
    for row in history or []:
        try:
            start, home, away, score_home, score_away = row
            start = _parse_time(start)
            score_home, score_away = float(score_home), float(score_away)
            if (
                start >= kickoff or not str(home).strip() or not str(away).strip()
                or _team_key(home) == _team_key(away)
                or score_home < 0 or score_away < 0
                or not math.isfinite(score_home) or not math.isfinite(score_away)
            ):
                continue
            clean_history.append((start, str(home), str(away), score_home, score_away))
        except (TypeError, ValueError, OverflowError):
            continue
    clean_history.sort(key=lambda row: row[0])

    appearances = {"a": [], "b": []}
    h2h = []
    for start, home, away, score_home, score_away in clean_history:
        home_key, away_key = _team_key(home), _team_key(away)
        if home_key == keys["a"] and away_key == keys["b"]:
            h2h.append((start, score_home, score_away))
        elif home_key == keys["b"] and away_key == keys["a"]:
            h2h.append((start, score_away, score_home))
        for side, key in keys.items():
            if key == home_key:
                scored, conceded, venue = score_home, score_away, "home"
                opponent = away_key
            elif key == away_key:
                scored, conceded, venue = score_away, score_home, "away"
                opponent = home_key
            else:
                continue
            if scored > conceded:
                points = 3 if sport == "football" else 1
            elif scored < conceded:
                points = 0
            else:
                points = 1 if sport == "football" else 0.5
            appearances[side].append({
                "start": start, "scored": scored, "conceded": conceded,
                "difference": scored - conceded, "points": points,
                "venue": venue, "opponent": opponent,
            })

    signals = []
    statuses = {kind: "insufficient_history" for kind in HISTORY_SIGNAL_TYPES}
    summaries = {}
    for side, rows in appearances.items():
        recent, previous = rows[-window:], rows[-2 * window:-window]
        summaries[side] = {
            "matches_available": len(rows),
            "recent_matches": len(recent),
            "recent_scored_per_match": round(_mean([r["scored"] for r in recent]), 3) if recent else None,
            "recent_conceded_per_match": round(_mean([r["conceded"] for r in recent]), 3) if recent else None,
            "recent_score_difference_per_match": round(_mean([r["difference"] for r in recent]), 3) if recent else None,
            "recent_points_per_match": round(_mean([r["points"] for r in recent]), 3) if recent else None,
            "home_matches": sum(r["venue"] == "home" for r in rows),
            "away_matches": sum(r["venue"] == "away" for r in rows),
        }

    # Opponent-quality-adjusted performance: actual results minus pre-match
    # Elo expectation, calculated without using the target event or future rows.
    residuals = _opponent_adjusted_residuals(history)
    for side in ("a", "b"):
        values = [value for _, value in residuals.get(keys[side], [])[-window:]]
        if len(values) >= 3:
            summaries[side]["opponent_adjusted_residual"] = round(_mean(values), 4)
    if all(summaries[s].get("opponent_adjusted_residual") is not None for s in ("a", "b")):
        delta = summaries["a"]["opponent_adjusted_residual"] - summaries["b"]["opponent_adjusted_residual"]
        if abs(delta) >= 0.15:
            side = "a" if delta > 0 else "b"
            signals.append({"type": "opponent_quality_adjusted_performance", "side": side,
                            "strength": round(abs(delta), 4),
                            "evidence": "Recent results exceeded pre-match Elo expectations more than the opponent's.",
                            "sample_matches": min(len(residuals.get(keys["a"], [])[-window:]), len(residuals.get(keys["b"], [])[-window:]))})
            statuses["opponent_quality_adjusted_performance"] = "assessed"

    # Scoring/defending trends compare each side with its own preceding window.
    for side in ("a", "b"):
        recent, previous = appearances[side][-window:], appearances[side][-2 * window:-window]
        if len(recent) >= 3 and len(previous) >= 3:
            scored_change = _mean([r["scored"] for r in recent]) - _mean([r["scored"] for r in previous])
            conceded_change = _mean([r["conceded"] for r in recent]) - _mean([r["conceded"] for r in previous])
            if scored_change >= 0.5:
                signals.append({"type": "scoring_momentum", "side": side,
                                "strength": round(scored_change, 3),
                                "evidence": "Scoring per match improved by at least 0.5 versus the preceding window.",
                                "sample_matches": len(recent) + len(previous)})
                statuses["scoring_momentum"] = "assessed"
            if conceded_change >= 0.5:
                opponent = "b" if side == "a" else "a"
                signals.append({"type": "defensive_deterioration", "side": opponent,
                                "strength": round(conceded_change, 3),
                                "evidence": f"Opponent {side.upper()} has conceded at least 0.5 more scores per match than in its preceding window.",
                                "sample_matches": len(recent) + len(previous)})
                statuses["defensive_deterioration"] = "assessed"

    # Home/away split is used only when the event's A/B order is a genuine
    # home/away orientation and enough same-venue observations exist.
    if sport in {"football", "basketball", "american_football", "ice_hockey", "baseball"}:
        a_home = [r["points"] for r in appearances["a"] if r["venue"] == "home"]
        b_away = [r["points"] for r in appearances["b"] if r["venue"] == "away"]
        if len(a_home) >= 3 and len(b_away) >= 3:
            delta = _mean(a_home) - _mean(b_away)
            if abs(delta) >= 0.6:
                side = "a" if delta > 0 else "b"
                signals.append({"type": "home_away_split", "side": side,
                                "strength": round(abs(delta), 3),
                                "evidence": "Venue-specific points per match show a material home-versus-away difference.",
                                "sample_matches": min(len(a_home), len(b_away))})
                statuses["home_away_split"] = "assessed"

    # Lower volatility is descriptive stability, not an automatic advantage.
    deviations = {}
    for side in ("a", "b"):
        diffs = [r["difference"] for r in appearances[side][-window:]]
        if len(diffs) >= 4:
            deviations[side] = statistics.pstdev(diffs)
    if len(deviations) == 2 and abs(deviations["a"] - deviations["b"]) >= 0.75:
        side = "a" if deviations["a"] < deviations["b"] else "b"
        signals.append({"type": "performance_consistency", "side": side,
                        "strength": round(abs(deviations["a"] - deviations["b"]), 3),
                        "evidence": "Recent score-difference volatility is lower than the opponent's; this indicates stability, not guaranteed superiority.",
                        "sample_matches": min(len(appearances["a"][-window:]), len(appearances["b"][-window:]))})
        statuses["performance_consistency"] = "assessed"

    # Head-to-head is reported only with at least three prior meetings.
    if len(h2h) >= 3:
        points_a = []
        for _, score_a, score_b in h2h[-5:]:
            points_a.append(3 if score_a > score_b and sport == "football" else
                            1 if score_a > score_b else
                            1 if score_a == score_b and sport == "football" else 0)
        points_b = []
        for _, score_a, score_b in h2h[-5:]:
            points_b.append(3 if score_b > score_a and sport == "football" else
                            1 if score_b > score_a else
                            1 if score_a == score_b and sport == "football" else 0)
        delta = _mean(points_a) - _mean(points_b)
        if abs(delta) >= 0.6:
            side = "a" if delta > 0 else "b"
            signals.append({"type": "head_to_head_matchup", "side": side,
                            "strength": round(abs(delta), 3),
                            "evidence": "Prior head-to-head results favour this participant; sample is explicitly limited to recorded meetings.",
                            "sample_matches": len(h2h[-5:])})
            statuses["head_to_head_matchup"] = "assessed"

    # Rest gap is a scheduling fact, not a physiological fatigue diagnosis.
    rest_days = {}
    for side in ("a", "b"):
        if appearances[side]:
            last = max(r["start"] for r in appearances[side])
            rest_days[side] = max(0.0, (kickoff - last).total_seconds() / 86400)
    if len(rest_days) == 2:
        delta = rest_days["a"] - rest_days["b"]
        if abs(delta) >= 2.0:
            side = "a" if delta > 0 else "b"
            signals.append({"type": "rest_advantage", "side": side,
                            "strength": round(abs(delta), 2),
                            "evidence": "This participant has at least two more days since its last recorded match.",
                            "rest_days_a": round(rest_days["a"], 2),
                            "rest_days_b": round(rest_days["b"], 2)})
            statuses["rest_advantage"] = "assessed"
        for side in ("a", "b"):
            if rest_days[side] < 2.0:
                signals.append({"type": "short_rest_fatigue", "side": side,
                                "strength": round(rest_days[side], 2),
                                "evidence": "Less than two days have elapsed since the last recorded match; fatigue itself is not directly measured.",
                                "rest_days": round(rest_days[side], 2)})
                statuses["short_rest_fatigue"] = "assessed"

    external, external_statuses = _external_signals(
        context if context is not None else event.get("match_intelligence_context"),
        kickoff,
    )
    signals.extend(external)
    statuses.update(external_statuses)
    return {
        "status": "evidence_available" if signals else "no_verified_signal",
        "teams": summaries,
        "signals": signals,
        "signal_status": statuses,
        "not_assessed_reason": "Final-score history cannot establish comeback sequences, xG/performance-versus-results, squad availability, tactical mismatch, motivation, travel burden, or odds movement. Those require timestamped pre-kickoff source context.",
        "use": "diagnostic_only_not_a_probability_or_betting_gate",
    }
