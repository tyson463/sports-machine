# Multi-Market Slip Engine (MMSE)

Status: Architecture approved; implementation pending.

## Product decision

Sports Machine will automatically analyse available markets for each verified fixture and construct slips in two modes:

1. **Combination mode:** place compatible selections together, including multiple markets from the same fixture when their joint probability can be estimated reliably.
2. **Distribution mode:** allocate selections across multiple slips while managing repeated fixture/team exposure and portfolio concentration.

Selection is automatic. The user supplies an objective/profile (for example target odds range, number of slips, leg limits, and risk ceiling); the engine chooses eligible selections and explains every inclusion and exclusion. It must never force a slip when evidence is insufficient.

Football is the first implementation target. The design should allow other sports through the existing sport/market registry without pretending those markets are already modelled or validated.

## Existing repository foundations

- `slip_builder.py`: current CSV-based builder; currently consumes approved home/away winner picks.
- `correlation_detector.py`: current fixture/team/league/shared-flag concentration checks.
- `sport_market_registry.py`: sport-specific market catalogue and readiness gates.
- `sports_market_store.py`: append-only event observations and market quote storage.
- `sports_data_contracts.py`: event and quote validation.
- `the_odds_api.py`: odds-provider adapter.
- `football_intelligence_service.py` and related football modules: fixture analysis.
- `main.py`: FastAPI integration point.

The new engine should extend these components rather than create a parallel application or replace the current builder before parity tests pass.

## Target pipeline

1. **Fixture gate** — verify event identity, competition, kickoff, status, and provider mapping. Reject stale, duplicate, started, postponed, or ambiguous fixtures.
2. **Market discovery** — obtain only markets actually returned by a connected provider and supported by a model. Registry catalogue entries alone do not imply provider availability.
3. **Quote normalization** — normalize event, market, selection, line/handicap, bookmaker/provider, decimal odds, and capture timestamp. Preserve provider provenance and quote freshness.
4. **Market analysis** — calculate calibrated probability estimates for each supported selection using football intelligence and market-specific models. Record model version, sample size, uncertainty, evidence timestamp, and data-quality status.
5. **Eligibility/value gate** — reject invalid odds, stale quotes, unsupported lines, missing probabilities, poor data quality, unvalidated models, and selections failing configurable probability/value/risk thresholds.
6. **Dependency modelling** — group selections by fixture and estimate joint probabilities for same-match combinations. Detect positive/negative dependence, logical conflicts, and duplicated outcomes.
7. **Candidate generation** — create single-market and same-match multi-market candidates, then cross-fixture combinations within user objectives and computational limits.
8. **Portfolio optimizer** — build one combined slip or distribute selections across multiple slips. Optimize objective subject to odds, leg, risk, correlation, exposure, and diversity constraints.
9. **Validation/explanation** — recompute joint probability, combined odds, implied probability, expected value, risk flags, and selection provenance. Return explicit reasons for excluded candidates.
10. **Outcome tracking** — persist immutable slip snapshots and settle each leg/market against verified results. Track calibration, market-level performance, joint-probability error, and portfolio outcomes.

## Core domain objects

### MarketSelection

Required fields:
- `event_id`, `sport`, `competition_id`, `kickoff`
- `market`, `selection`, optional `line` / `handicap`
- `decimal_odds`, `provider`, `captured_at`
- `probability` (nullable until a validated model supplies it)
- `model_id` / `model_version`, `uncertainty`, `data_quality`
- `eligibility_status`, `exclusion_reasons`

A selection is not eligible merely because an odds quote exists.

### SlipObjective

- `mode`: `combine`, `distribute`, or `both`
- `slip_count`, `min_legs`, `max_legs`
- optional `min_combined_odds`, `max_combined_odds`
- `risk_profile` and maximum accepted uncertainty/correlation
- `max_selections_per_event`, `max_event_exposure`, `max_team_exposure`
- `allow_same_match_multi_market` (default true only where joint modelling is validated)

### Slip

- stable ID, creation timestamp, objective snapshot, engine version
- ordered legs with source quote and model references
- combined odds, joint probability, implied probability, expected value
- correlation/dependency summary, risk grade, explanation
- status and settlement record

## Probability and correlation rules

- Decimal combined odds may be calculated as the product of decimal leg odds for a standard accumulator, subject to bookmaker rules and quote availability.
- **Never calculate a same-match multi-market joint probability by blindly multiplying marginal probabilities.**
- For selections from independent fixtures, multiplication is only an approximation and may be used only when the independence assumption is documented and exposure dependencies are checked.
- Same-event combinations require a validated joint model, conditional probability model, or calibrated score-state simulation. If unavailable, reject the combination or keep only one selection from that event.
- Detect mutually exclusive or logically incompatible selections (for example, contradictory match outcomes).
- Correlation detection must be event/market aware; a repeated fixture is not automatically a reason to discard every multi-market combination. It must be assessed by the joint model.
- Expected value must use joint probability: `EV = joint_probability * decimal_odds - 1`. It is an estimate, not a guarantee.
- Never describe model probability as certainty. Expose uncertainty and calibration quality.

## Automatic optimization

The optimizer should support two output strategies:

### Combination
Generate candidate slips from eligible selections. Prefer high-quality evidence and calibrated joint probability while respecting the requested odds/leg/risk constraints. Same-match selections are permitted only when their dependency model is available and validated.

### Distribution
Allocate eligible selections across the requested number of slips. Balance quality and portfolio diversity; cap repeated event/team exposure; avoid placing highly dependent selections together; and avoid copying the same weak leg into every slip. Optimize the whole set of slips, not each slip in isolation.

### Both
Return both strategies from the same immutable eligible-selection pool, with independent objective evaluation and clear labels. Do not double-count the two strategies as independent bets in portfolio risk reporting.

The optimizer must return fewer slips than requested, or no slips, when constraints cannot be met. It must not weaken safety gates to fill a quota.

## Proposed API surface

Add versioned endpoints in `main.py` after the service layer is implemented:

- `POST /football/markets/analyze` — analyze verified fixtures and return eligible/ineligible market selections with evidence.
- `POST /slips/generate` — accept a SlipObjective and fixture/event scope; return combination, distribution, or both.
- `GET /slips/{slip_id}` — retrieve an immutable generated slip and explanation.
- `GET /slips/{slip_id}/settlement` — retrieve verified leg and slip outcomes.
- `GET /slips/performance` — report calibration and historical performance by market/model/strategy.

Keep request/response schemas in dedicated contracts; keep route handlers thin. Do not expose a live betting-placement endpoint as part of this feature.

## Suggested module boundaries

- `market_selection_service.py`: provider quotes + supported model outputs -> normalized eligible market selections.
- `market_probability_service.py`: market-specific marginal and joint probability interfaces; calibration metadata.
- `market_dependency.py`: logical conflicts, same-event dependencies, cross-event concentration.
- `multi_market_optimizer.py`: candidate generation and constrained combination/distribution optimization.
- `slip_repository.py`: durable slip snapshots and settlement records.
- `slip_schemas.py`: request/response/domain validation.
- `tests/test_market_selection_service.py`
- `tests/test_market_dependency.py`
- `tests/test_multi_market_optimizer.py`
- `tests/test_multi_market_api.py`

These are proposed boundaries, not claims that the files or services already exist.

## Implementation sequence and acceptance gates

### Phase 0 — preserve and audit
- Keep existing `slip_builder.py` behavior covered by regression tests.
- Audit current odds ingestion, event identity, quote freshness, and persistence limitations.
- Confirm what The Odds API account actually returns for football markets; do not infer coverage from the registry.

### Phase 1 — normalized market selection
- Define and validate selection schemas.
- Connect provider quotes to verified event IDs.
- Support only markets with both real quote coverage and a tested probability model.
- Test stale quotes, duplicate events, missing lines, malformed odds, and provider mismatch.

### Phase 2 — dependency-aware combinations
- Add explicit same-event dependency interface.
- Initially reject same-event multi-market combinations when no validated joint estimate exists.
- Add logical-conflict tests and calibrated joint-probability tests before enabling any same-match combinations.

### Phase 3 — automatic combination and distribution optimizer
- Implement deterministic candidate generation and constrained portfolio allocation.
- Test odds/leg limits, exposure caps, repeated fixture handling, empty pools, and impossible objectives.
- Return explanation and exclusion reasons for every generated result.

### Phase 4 — API and persistence
- Add versioned endpoints and durable slip snapshots.
- Ensure deployment storage is persistent before relying on local SQLite for production slip history.
- Add idempotency and audit metadata.

### Phase 5 — historical validation and controlled release
- Backtest using time-correct odds snapshots and verified outcomes; prevent look-ahead leakage.
- Evaluate Brier score/log loss, calibration by market, joint-probability calibration, and strategy-level return/variance.
- Compare against simple baselines and report sample sizes/confidence intervals.
- Keep markets in shadow mode until each model and joint model passes predeclared validation gates. No automatic promotion from catalogue/planned to validated/live.

## Non-negotiable safeguards

- No fabricated markets, odds, probabilities, line values, provider coverage, or results.
- No forced slips and no silent fallback to unvalidated probability assumptions.
- No same-match combination without validated joint probability.
- No hidden duplicate exposure across distributed slips.
- Every output must be reproducible from saved quote/model/objective snapshots.
- This feature generates research slips only; it does not place bets or guarantee outcomes.
