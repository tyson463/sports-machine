# Probability calibration foundation

The Sports Machine prediction engine currently uses heuristic probabilities.
This module adds a reusable research-only temperature-scaling workflow.

## Safe workflow

1. Generate archived forecasts using only information available before each kickoff.
2. Split forecasts chronologically. Never randomly mix later fixtures into training.
3. Fit one temperature on the earlier training window with
   `fit_temperature(training_records)`.
4. Freeze that temperature.
5. Evaluate it once on a later untouched holdout with
   `evaluate_temperature(holdout_records, temperature)`.
6. Compare both log loss and multiclass Brier score against the raw engine and
   a bookmaker-implied probability baseline on the exact same holdout fixtures.
7. Keep the calibrator out of automated slips unless the holdout sample is
   sufficiently large, the improvement is stable, and a separately reviewed
   promotion decision is made.

## Important limits

- This module does not fetch data, create historical forecasts, or prove that
  the current predictor is accurate.
- The caller must enforce the chronological split; the module cannot infer
  whether records are from the past or future.
- Fitting and holdout metrics are explicitly labelled research-only.
- A lower training loss is not evidence of improved future performance.
- Calibration does not by itself create positive betting value or guarantee
  winning selections.
