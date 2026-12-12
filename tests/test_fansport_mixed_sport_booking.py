"""Regression tests for provider participant-order differences in mixed-sport slips."""
import unittest

from fansport_booking import _desired_outcome, _event_matches_leg, _find_market


class MixedSportParticipantOrderTests(unittest.TestCase):
    def setUp(self):
        self.leg = {
            "sport": "tennis",
            "participant_a": "Player A",
            "participant_b": "Player B",
            "market": "match winner",
            "selection": "Player A",
            "odds": 1.85,
        }

    def test_exact_fixture_matches_when_provider_order_is_reversed(self):
        event = {
            "confidence": "exact",
            "bookable": True,
            "home": "Player B",
            "away": "Player A",
        }
        self.assertTrue(_event_matches_leg(event, self.leg))

    def test_fixture_still_requires_exact_bookable_match(self):
        event = {
            "confidence": "fuzzy",
            "bookable": True,
            "home": "Player B",
            "away": "Player A",
        }
        self.assertFalse(_event_matches_leg(event, self.leg))
        event["confidence"] = "exact"
        event["bookable"] = False
        self.assertFalse(_event_matches_leg(event, self.leg))

    def test_selected_participant_maps_to_actual_provider_side(self):
        event = {"home": "Player B", "away": "Player A"}
        self.assertEqual(_desired_outcome(self.leg, event), "away")
        other = dict(self.leg, selection="Player B")
        self.assertEqual(_desired_outcome(other, event), "home")

    def test_market_key_resolves_correct_player_after_reversal(self):
        event = {
            "event_id": "tennis:fixture:1",
            "home": "Player B",
            "away": "Player A",
            "markets": [{
                "canonical_market": "match winner",
                "line": None,
                "outcomes": [
                    {"canonical_outcome": "Player B", "key": "player-b-key", "available": True, "odds": "2.0"},
                    {"canonical_outcome": "Player A", "key": "player-a-key", "available": True, "odds": "1.85"},
                ],
            }],
        }
        pick = _find_market(self.leg, event, bookmaker_name="Test Bookmaker")
        self.assertEqual(pick["key"], "player-a-key")
        self.assertEqual(pick["home_team"], "Player B")
        self.assertEqual(pick["away_team"], "Player A")


if __name__ == "__main__":
    unittest.main()
