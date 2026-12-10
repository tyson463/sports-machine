# Multi-Market Slip Engine (MMSE)

**Status:** Architecture approved; phased implementation underway  
**Control model:** Hybrid AI recommendations with explicit user approval  
**Slip modes:** Combine and distribute  
**Initial scope:** Football-first, reusing existing Sports Machine infrastructure

## 1. Product decision

Sports Machine will automatically scan supported, available markets for each verified fixture and generate proposals in two modes:

1. **Combination:** combine compatible selections, including multiple markets from one match only when a validated joint-probability method supports them.
2. **Distribution:** allocate selections across multiple slips while managing repeated fixture/team exposure, correlated risk, and portfolio concentration.
3. **Both:** return both strategies from the same eligible candidate pool, clearly separated and not misrepresented as independent portfolios.

**Hybrid control is mandatory:** AI performs scanning, analysis, ranking, optimization, and explanation. The user reviews the proposals and may approve, remove, edit, reject, or request regeneration. The system must never silently mutate an approved proposal. An edit creates a new version and requires recalculation and fresh approval. No automatic bookmaker submission or staking is included.

The user supplies the objective/profile (for example target odds range, number of slips, leg limits, and risk ceiling). The engine chooses eligible selections automatically and explains every inclusion and exclusion. It must return fewer slips or no slip when evidence or constraints are insufficient; it must not force a quota.

Football is the first implementation target. The design may later support other sports through the existing registry, without implying those markets are already modelled, supplied by a provider, or validated.

## 2. Existing repository foundations and integration

Extend the existing application; do not rebuild it or replace the current builder before parity tests pass.

| Existing component | MMSE responsibility / current limitation |
|---|---|
| `slip_builder.py` | Existing CSV-based builder consumes approved home/away winner picks and builds odds-target/exact-ten slips. Preserve its behavior with regression tests while introducing the common candidate interface. |
| `correlation_detector.py` | Existing initial shared-risk, fixture/team and league-concentration checks. Extend to event/market dependencies and cross-slip exposure. |
| `sport_market_registry.py` | Source of sport-specific market identifiers and readiness gates. Catalogue membership alone does not enable a market. |
| `sports_data_contracts.py` | Validates events and quotes. Extend carefully for stable quote identity, bookmaker, line point, and settlement metadata. |
| `sports_market_store.py` | Append-only event and quote observations. Its current quote uniqueness key omits bookmaker and point; correct this before relying on multi-bookmaker or alternate-line ingestion. |
| `the_odds_api.py` | Existing opt-in provider adapter. Current football mapping covers h2h → 1X2 and totals → totals; it does not establish provider availability for football corners, cards, BTTS, team totals, or Asian handicap. |
| Football prediction/intelligence modules | Supply fixture-level features and existing 1X2 probabilities. Add market-specific estimators only when evidence and validation gates support them. |
| `main.py` | FastAPI integration point; keep route handlers thin and put business logic in services. |
| `evidence_vault.py` | Append immutable proposal, approval, edit, rejection, and settlement snapshots with model/data versions. |
| Results Tracker / Prediction Autopsy | Evaluate market-level and slip-level outcomes, calibration, and failure patterns. |

**Important:** the current slip builder multiplies individual leg probabilities and is designed around one winner pick per fixture. It is not suitable for same-match multi-market probability calculations. Do not reuse that assumption for dependent selections.

## 3. Target pipeline

1. **Fixture gate** — verify event identity, competition, kickoff, status, and provider mapping. Reject stale, duplicate, started, postponed, or ambiguous fixtures.
2. **Market discovery** — obtain only markets actually returned by a connected provider and supported by a validated model. Registry entries alone do not prove availability.
3. **Quote normalization** — normalize event, market, selection, line/handicap, bookmaker/provider, decimal odds, and capture timestamp. Preserve provenance and freshness.
4. **Market analysis** — calculate calibrated probability estimates using market-specific models. Record model version, sample size, uncertainty, evidence timestamp, and data-quality state.
5. **Eligibility/value gate** — reject invalid odds, stale quotes, unsupported lines, missing probabilities, poor data quality, unvalidated models, and candidates failing configured risk/value thresholds.
6. **Dependency modelling** — group selections by fixture and estimate joint probabilities for same-match combinations. Detect positive/negative dependence, logical conflicts, and duplicate outcomes.
7. **Candidate generation** — create single-market and eligible same-match multi-market candidates, then cross-fixture combinations within explicit user objectives and computational limits.
8. **Portfolio optimizer** — generate combination and distribution proposals subject to odds, leg, risk, correlation, exposure, and diversity constraints.
9. **Hybrid review** — explain selections, exclusions, quote provenance, uncertainty, and slip-level calculations. User can approve, edit, remove, reject, or regenerate.
10. **Outcome tracking** — persist immutable proposal/decision snapshots and settle each leg against verified results. Track calibration, market-level performance, joint-probability error, and portfolio outcomes.

## 4. Core domain contracts

### MarketSelection

Required fields:
- `candidate_id`, `event_id`, `sport`, `competition_id`, `kickoff`
- `market_id`, `selection_id`, human-readable market/selection labels
- `line_point` (explicit, nullable), `settlement_rules_version`
- `provider_id`, `bookmaker_id`, decimal `odds`, `captured_at`
- `model_probability` (nullable until supplied by a validated model), `probability_model_version`
- `fair_odds` and `expected_value` only when calculable
- `evidence_status`, `freshness_status`, `uncertainty`, `risk_flags`
- `eligibility_status` and machine-readable exclusion reasons

Do not merge quotes that differ by bookmaker, line point, selection, or capture time. Update the existing SQLite quote identity so bookmaker and point cannot silently collide. Preserve the full raw/normalized payload and expose bookmaker and point as queryable fields.

### SlipObjective

- `mode`: `combine`, `distribute`, or `both`
- `slip_count`, `min_legs`, `max_legs`
- optional `min_combined_odds`, `max_combined_odds`
- `risk_profile`, maximum accepted uncertainty/correlation
- `max_selections_per_event`, `max_event_exposure`, `max_team_exposure`
- `allow_same_match_multi_market` (enabled only where joint modelling is validated)

### SlipProposal

- stable `proposal_id`, `version`, creation timestamp, objective snapshot, optimizer version
- `mode` and ordered slips with candidate IDs and source quote/model references
- combined odds, joint probability (nullable if not defensibly estimable), implied probability, expected value (nullable if not estimable)
- dependency/correlation summary, risk flags, explanations, exclusion reasons
- `input_snapshot_id` and status: `proposed`, `edited`, `approved`, `rejected`, or `superseded`

### UserDecision

Record action, timestamp, proposal version, changed candidate IDs, and optional reason. Approval applies only to the exact proposal version reviewed. Any edit creates a new version and requires fresh validation and approval.

## 5. Probability, value, and dependency rules

- Decimal accumulator odds may be calculated from the individual decimal prices, subject to bookmaker rules and quote availability.
- **Never calculate a same-match multi-market joint probability by blindly multiplying marginal probabilities.**
- Same-event combinations require a validated joint model, conditional probability model, or calibrated score-state simulation. If unavailable, reject the combination or retain only one selection from that event.
- For different fixtures, multiplication is an approximation that may be used only with an explicit independence assumption and cross-event exposure checks.
- Detect mutually exclusive or logically incompatible selections.
- A repeated fixture is not automatically grounds to discard every multi-market combination; assess it with the event-level dependency model.
- Expected value uses joint probability: `EV = joint_probability * decimal_odds - 1`. It is an estimate, not a guarantee.
- Keep model probability distinct from bookmaker-implied probability. Expose uncertainty and calibration quality.

## 6. Optimization modes

### Combine

Build one slip from compatible candidates. Multiple selections from one event are allowed only when settlement definitions and line points are known, the joint outcome is modelled or conservatively treated, there is no logical contradiction, quotes are fresh/consistent, and event exposure remains within limits.

If no defensible joint estimate exists, mark joint probability and EV unavailable and do not rank the combination as a probability-backed optimized slip.

### Distribute

Allocate eligible candidates across the requested slips. Optimize the portfolio as a whole, not each slip independently. Balance quality and diversity; cap repeated event/team exposure; avoid copying the same weak leg into every slip; and report overlap and shared risk across slips.

### Both

Return both strategies from the same immutable eligible-selection pool, with independent objective evaluation and clear labels. Do not count the two alternative strategies as independent bets in portfolio-risk reporting.

### Objective and constraints

The objective is configurable (for example, maximize estimated expected value subject to evidence and exposure limits, or target an odds band subject to risk limits). Never optimize only for the largest displayed odds. If constraints cannot be satisfied, return fewer slips or no proposal; never weaken eligibility gates to fill a quota.

## 7. Hybrid review workflow

1. User requests a build and selects combine, distribute, or both; constraints are supplied explicitly or use documented defaults.
2. AI returns ranked proposals with per-selection rationale, exclusions, quote provenance, uncertainty, dependencies, and slip-level calculations.
3. User may approve, remove a leg, replace a leg, edit constraints, reject, or regenerate.
4. Every change reruns quote freshness, compatibility, joint-probability, odds, and risk checks.
5. Approval freezes a versioned proposal snapshot. No background mutation and no automatic bookmaker submission.
6. Settled outcomes feed the Results Tracker and Prediction Autopsy; reporting separates market accuracy, calibration, slip hit rate, and return.

## 8. API surface and implementation status

- `POST /slips/markets/candidates` — implemented initial candidate eligibility analysis using verified event and quote contracts. Model-backed eligibility requires explicit validated probability metadata.
- `POST /slips/markets/dependencies` — implemented structural same-event exposure and obvious conflict checks. It does not estimate correlation or joint probabilities.
- `POST /slips/generate` — implemented conservative combine/distribute proposal generation. Same-event combinations are disabled; cross-event probability products are labelled as an independence assumption. All proposals require user approval.
- `POST /football/markets/analyze` — future provider-backed market discovery and analysis workflow.
- `POST /slips/generate` — future SlipObjective-driven combination/distribution optimizer.
- `GET /slips/proposals/{proposal_id}` — retrieve proposal and evidence summary.
- `POST /slips/proposals/{proposal_id}/actions` — versioned `approve`, `reject`, `remove_candidate`, `replace_candidate`, `edit_constraints`, or `regenerate` actions.
- `GET /slips/performance` — report settled performance and calibration by market, model version, and slip mode.

Use typed request/response schemas, validation errors, bounded candidate counts, and idempotency keys for mutating actions. Do not expose provider credentials or add a bet-placement endpoint as part of this feature.

## 9. Suggested module boundaries

- `market_selection_service.py`: provider quotes + supported model outputs → normalized eligible market selections.
- `market_probability_service.py`: market-specific marginal and joint probability interfaces; calibration metadata.
- `market_dependency.py`: logical conflicts, same-event dependencies, and cross-event concentration.
- `multi_market_optimizer.py`: candidate generation and constrained combination/distribution optimization.
- `slip_repository.py`: durable proposal snapshots, versioned user decisions, and settlement records.
- `slip_schemas.py`: request/response/domain validation.
- tests: market selection, quote identity/migration, dependency logic, optimizer, hybrid actions, and API behavior.

`market_selection_service.py`, `market_dependency.py`, and `multi_market_optimizer.py` are implemented as initial foundations. The optimizer produces unapproved proposals and currently restricts each slip to one selection per event; it does not provide a validated same-event joint-probability model. The remaining module boundaries are proposed, not claims that those services already exist.

## 10. Delivery sequence and acceptance gates

### Phase 0 — preserve and audit
- Keep existing `slip_builder.py` behavior covered by regression tests.
- Audit odds ingestion, event identity, quote freshness, and persistence.
- Confirm actual provider/account football-market coverage; do not infer coverage from the registry.
- Correct bookmaker/point-aware quote identity before multi-bookmaker or alternate-line ingestion.

### Phase 1 — normalized market selection
- [x] Initial candidate eligibility service and API route.
- [x] Quote freshness, event identity, and explicit validated-model metadata gates.
- [ ] Provider-backed candidate ingestion and typed candidate/proposal/decision schemas.
- Connect provider quotes to verified event IDs.
- Adapt existing 1X2 predictions as the first market candidate source.
- Support only markets with real quote coverage and a tested probability model.
- Test stale quotes, duplicate events, missing lines, malformed odds, and provider mismatch.

### Phase 2 — dependency-aware combination
- [x] Initial same-event grouping and structural conflict checks.
- [x] Conservative optimizer blocks multiple selections from the same event in a slip.
- [ ] Add validated same-event joint probability estimation and calibration.
- Initially reject same-event multi-market combinations when no validated joint estimate exists.
- Add calibrated joint-probability tests before enabling any same-match combinations.

### Phase 3 — automatic combination and distribution optimizer
- Implement deterministic candidate generation and constrained portfolio allocation.
- Test odds/leg limits, exposure caps, repeated fixtures, overlap, empty pools, and impossible objectives.
- Return explanations and exclusion reasons for every generated result.

### Phase 4 — hybrid review and persistence
- Add versioned approve/edit/remove/reject/regenerate actions.
- Archive proposal and decision snapshots in the Evidence Vault.
- Add durable storage and idempotency; verify deployment storage is persistent before relying on SQLite for production proposal history.

### Phase 5 — historical validation and controlled release
- Backtest using time-correct odds snapshots and verified outcomes; prevent look-ahead leakage.
- Evaluate Brier score, log loss, calibration by market, joint-probability calibration, and strategy-level return/variance.
- Compare against simple baselines and report sample sizes/confidence intervals.
- Keep each market/joint model in shadow mode until its predeclared validation gates pass. No automatic promotion from catalogue/planned to validated/live.

## 11. Non-negotiable safeguards

- No fabricated markets, odds, probabilities, line values, provider coverage, or results.
- No forced slips and no silent fallback to unvalidated probability assumptions.
- No same-match combination without a validated joint-probability method.
- No hidden duplicate exposure across distributed slips.
- Every output must be reproducible from saved quote, model, and objective snapshots.
- The feature generates research slip proposals only; it does not place bets or guarantee outcomes.


## 12. Experimental football score-grid market engine (December 2026)

A new `market_probability_service.py` module now converts supplied home/away expected-goal rates into one normalized scoreline distribution and derives coherent marginal probabilities for 1X2, double chance, BTTS, match totals, and team totals. Integer totals preserve push probability. The module reports the omitted Poisson tail mass and marks every output `experimental_unvalidated`.

This is a probability-distribution adapter, not a fitted forecasting model: it does not estimate expected goals, model injuries or lineup changes, correct low-score dependence, or calibrate outputs. It is deliberately not registered in `VALIDATED_MARKET_MODELS` and is not eligible to generate production selections. The next gates are: (1) fit league/team attack and defence rates using only pre-kickoff data; (2) add appropriate low-score correction and market-specific calibration; (3) chronological walk-forward evaluation against de-vigged closing prices; (4) only then submit a market-specific validation report for review.

The continuous football booking-code scan has also been widened from 1X2-only to request stored 1X2, double-chance, draw-no-bet, totals, BTTS, Asian handicap, corners, and cards quotes. Its quote-age ceiling is now 60 minutes and the bookmaker minimum is three. The scan can only use markets actually ingested and normalized by connected providers; requesting a market does not create coverage. Current PinnFeed normalization maps football moneyline, total, and spread; SportyBet currently supplies 1X2 only. Other markets remain absent unless another connected provider supplies them. Same-fixture market combinations remain disabled until a joint model is validated.
