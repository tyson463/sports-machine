# Match intelligence evidence layer

The multi-signal layer is diagnostic only. It does not change Elo or totals
probabilities, does not override the model-price edge, and does not create
betting eligibility.

## Signals derived from completed results

- `opponent_quality_adjusted_performance`: recent outcomes relative to each
  opponent's pre-match Elo expectation.
- `home_away_split`: venue-specific points-per-match contrast, only for
  sports and event orientation with a usable home/away interpretation.
- `scoring_momentum`: recent scoring average versus the preceding window.
- `defensive_deterioration`: increased scores conceded versus the preceding
  window; the signal points to the opposing participant.
- `performance_consistency`: lower recent score-difference volatility. This
  is a stability descriptor, not proof of superiority.
- `head_to_head_matchup`: prior direct meetings, requiring at least three.
- `rest_advantage` and `short_rest_fatigue`: elapsed time since the last
  recorded match. These are schedule proxies, not physiological measurements.

All history features use completed results strictly before the target kickoff.
Minimum samples are enforced. The returned team summaries and signal statuses
show where evidence was or was not available.

## Signals requiring additional source feeds

The following context keys are accepted under an event's
`match_intelligence_context` object:

- `comeback_ability`
- `performance_vs_results` (for example, expected-goals or equivalent
  opportunity-quality evidence)
- `squad_availability`
- `market_movement`
- `tactical_mismatch`
- `situational_motivation`
- `travel_fatigue`

Each context value must be an object with:
- `side`: `a` or `b`
- `evidence`: concise factual description
- `source`: source/provider identifier
- `observed_at`: timezone-aware timestamp strictly before kickoff
- `verified`: boolean set to `true` only by a trusted upstream ingestion adapter

Optional descriptive fields include `sample_matches`, `metric`, `change`,
and `availability_impact`. Entries without verified provenance, source, valid timestamp, side or
evidence are rejected. Post-kickoff observations are rejected. This code does
not itself fetch or verify third-party provider data; an upstream ingestion
adapter must establish provenance before passing context.

## Validation

The chronological walk-forward evaluator now reports cohorts for both recent
form and the extended result-derived signals. Each cohort is compared with the
same historical base-rate benchmark using paired log-loss and Brier-score
improvements. A signal cohort is not evidence of causal impact or betting
profitability. Require sufficient independent out-of-sample observations,
calibration checks and monitoring before any signal is considered for
decision-making.

No signal is promoted into a probability adjustment or slip gate by this
change.
