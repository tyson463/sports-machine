import unittest
from datetime import datetime, timedelta, timezone

from independent_sports_predictor import predict_event, predict_upcoming_events


class IndependentSportsPredictorTests(unittest.TestCase):
    def setUp(self):
        self.kickoff = datetime(2026, 12, 20, tzinfo=timezone.utc)
        self.event = {
            "event_id": "future-1",
            "sport": "basketball",
            "competition_id": "nba",
            "start_time": self.kickoff.isoformat(),
            "participant_a": "Team A",
            "participant_b": "Team B",
        }
        self.results = []
        start = self.kickoff - timedelta(days=30)
        for index in range(24):
            a, b = (("Team A", "Team C") if index % 2 == 0 else ("Team B", "Team C"))
            winner_a = index % 3 != 0
            self.results.append({
                "event_id": f"past-{index}",
                "sport": "basketball",
                "competition_id": "nba",
                "start_time": (start + timedelta(days=index)).isoformat(),
                "participant_a": a,
                "participant_b": b,
                "score_a": 110 if winner_a else 95,
                "score_b": 95 if winner_a else 110,
            })
        # Add enough direct Team A / Team B meetings to qualify both.
        for index in range(10):
            self.results.append({
                "event_id": f"head-{index}",
                "sport": "basketball",
                "competition_id": "nba",
                "start_time": (start + timedelta(days=index, hours=1)).isoformat(),
                "participant_a": "Team A",
                "participant_b": "Team B",
                "score_a": 110,
                "score_b": 90,
            })

    def test_prediction_is_independent_of_odds(self):
        first = predict_event(self.event, self.results)
        changed = [dict(row, odds=1.01, bookmaker="Book A") for row in self.results]
        second = predict_event(self.event, changed)
        self.assertEqual(first["probabilities"], second["probabilities"])
        self.assertFalse(first["bookmaker_odds_used"])
        self.assertFalse(first["market_quotes_used"])
        self.assertEqual(first["probability_source"], "historical_results_only")

    def test_future_results_are_excluded(self):
        future = dict(self.results[0], event_id="future-result",
                      start_time=(self.kickoff + timedelta(days=1)).isoformat(),
                      score_a=0, score_b=1000)
        first = predict_event(self.event, self.results)
        second = predict_event(self.event, self.results + [future])
        self.assertEqual(first["probabilities"], second["probabilities"])

    def test_wrong_competition_is_not_used(self):
        other = dict(self.results[0], event_id="other-comp", competition_id="wnba",
                     sport="basketball")
        result = predict_event(self.event, [other])
        self.assertEqual(result["status"], "insufficient_history")
        self.assertIsNone(result["probabilities"])

    def test_insufficient_history_does_not_invent_probability(self):
        result = predict_event(self.event, self.results[:4])
        self.assertEqual(result["status"], "insufficient_history")
        self.assertIsNone(result["probabilities"])

    def test_duplicate_conflicting_score_event_is_discarded(self):
        conflicting = dict(self.results[0], score_a=0, score_b=999)
        result = predict_event(self.event, self.results + [conflicting])
        self.assertEqual(result["status"], "prediction_available")
        self.assertLess(result["historical_events"], len(self.results))


    def test_tied_scores_are_excluded_from_non_football_elo_history(self):
        tied = dict(self.results[0], event_id="tied-invalid", score_a=100, score_b=100)
        baseline = predict_event(self.event, self.results)
        with_tie = predict_event(self.event, self.results + [tied])
        self.assertEqual(baseline["historical_events"], with_tie["historical_events"])
        self.assertEqual(baseline["probabilities"], with_tie["probabilities"])

    def test_football_draw_probability_is_smoothed_above_zero(self):
        event = dict(self.event, sport="football", competition_id="eng_premier_league")
        history = []
        start = self.kickoff - timedelta(days=30)
        for index in range(30):
            history.append({
                "event_id": f"football-{index}",
                "sport": "football",
                "competition_id": "eng_premier_league",
                "start_time": (start + timedelta(days=index)).isoformat(),
                "participant_a": "Team A" if index % 2 == 0 else "Team B",
                "participant_b": "Team B" if index % 2 == 0 else "Team A",
                "score_a": 2 if index % 2 == 0 else 0,
                "score_b": 0 if index % 2 == 0 else 1,
            })
        # Both participants need at least five valid appearances; all results
        # are decisive, so an unsmoothed estimate would assign draw probability 0.
        result = predict_event(event, history)
        self.assertEqual(result["status"], "prediction_available")
        self.assertGreater(result["probabilities"]["draw"], 0.0)

    def test_batch_reports_each_event(self):
        rows = predict_upcoming_events([self.event], self.results)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["prediction"]["status"], "prediction_available")


if __name__ == "__main__":
    unittest.main()
