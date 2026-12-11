"""Generate football slips locally from the same verified market engine used by the API."""
import json
import os
from pathlib import Path

from multi_sport_slip_service import build_multi_sport_slips
from sports_market_store import connect

DEFAULT_MARKETS = [
    "1x2", "totals", "both_teams_to_score", "double_chance",
    "draw_no_bet", "asian_handicap",
]


def generate():
    connection = connect()
    try:
        result = build_multi_sport_slips(
            connection,
            sports=["football"],
            allowed_markets=DEFAULT_MARKETS,
            max_quote_age_minutes=int(os.getenv("FOOTBALL_MARKET_MAX_AGE_MINUTES", "60")),
            horizon_hours=72,
            min_bookmakers=3,
            min_combined_odds=float(os.getenv("FOOTBALL_SLIP_MIN_ODDS", "2.5")),
            max_combined_odds=float(os.getenv("FOOTBALL_SLIP_MAX_ODDS", "3.49")),
        )
    finally:
        connection.close()
    output = Path(os.getenv("FOOTBALL_SLIP_OUTPUT", "football_booking_slips.json"))
    output.write_text(json.dumps(result, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps({
        "status": result.get("status"),
        "raw_market_candidate_count": result.get("raw_market_candidate_count"),
        "candidate_count": result.get("candidate_count"),
        "slip_eligible_candidate_count": result.get("slip_eligible_candidate_count"),
        "eligible_slip_count": result.get("eligible_slip_count"),
        "markets": sorted({item.get("market") for item in result.get("candidate_pool", [])}),
    }, sort_keys=True))
    return result


if __name__ == "__main__":
    generate()
