# Sports Machine

A multi-sport market-intelligence platform with a football-first analysis pipeline. It ingests fixture and bookmaker data, compares market prices, tracks price movement, explains data quality, and produces proposals only when the configured evidence gates are met.

## Current status

The live platform has multi-sport provider ingestion and descriptive market comparison. Bookmaker-implied probabilities are not independent predictions. The cross-sport model registry has no validated models yet, so the new event-intelligence API explicitly reports predictions as unavailable until a sport/competition/market model passes chronological out-of-sample validation. Automated bet placement remains disabled.

## Current pipeline

1. Load historical results and upcoming fixtures.
2. Build Elo ratings and match reports from form, venue performance, opponent strength, fixture congestion, and optional squad information.
3. Produce home/draw/away probabilities.
4. Apply WIN MODE, bookmaker comparison, draw-risk checks, hidden-risk checks, an independent challenger, and value checks.
5. Save dated picks and score them against later results.
6. Build candidate slips only when the day-level risk gate permits it.\n7. Archive each daily decision in the hash-chained Evidence Vault.\n8. Run the Prediction Autopsy against archived picks and settled outcomes.

## Core architecture: implementation status

| Core layer | Current repository status |
|---|---|
| Football Intelligence | Partially implemented: match analysis and daily fixture pipeline |
| Bad Day Detector | Initial implementation: GOOD / MIXED / BAD / UNKNOWN |
| Information Reliability Score | Initial scoring module implemented with provenance, freshness, and verified / unconfirmed / missing states; integration with live source metadata remains pending |
| Trap Detector | Initial unified score integrated into daily picks; TRAP-rated selections excluded from slip candidates |
| Hidden Risk Detector | Partial: form and fixture-congestion flags |
| Independent Challenger | Initial implementation: separate goal-based model |
| WIN MODE | Implemented in the prediction pipeline |
| Probability Engine | Implemented; calibration and validation remain ongoing |
| Bookmaker Challenger | Partial: odds blend, market comparison, and value checks |
| Correlation Detector | Initial implementation: shared-risk and league-concentration checks in slip construction |
| Slip Builder | Implemented: up to 10 odds-target slips (2.50–3.00) and up to 10 exact-ten slips, subject to qualification and risk gates |
| Results Tracker | Dated pick scoring plus append-only source-aware result observations; conflicting source outcomes are marked DISPUTED |
| Failure Intelligence | Partial: failure report utilities |
| Prediction Autopsy | Initial dedicated module: accuracy, log loss, Brier score, confidence calibration, and inspectable misses |
| Self-Improvement Engine | Partial: tuning and validation scripts; no controlled promotion process |
| Shadow Model | Not yet implemented |
| Model Version Control | Initial implementation: version constant and history |
| Evidence Vault | Initial hash-chained SQLite snapshots; daily picks pipeline archives decisions and source references, with source evidence explicitly unconfirmed |
| Live Intelligence Monitor | Initial event-ingestion and alert-assessment contract implemented; provider connection and scheduled monitoring remain pending |

## Information Reliability Score

The initial `information_reliability.py` module scores evidence records using explicit status, named source, timezone-aware observation time, freshness limit, and configurable weight. Claims marked verified are downgraded when provenance is missing, the timestamp is invalid, or the evidence is stale. Empty evidence returns UNKNOWN rather than a fabricated confidence score.

The module is tested independently. The daily picks pipeline is not yet wired to authoritative source-level metadata, so this score must not be presented as a live fixture reliability rating until those integrations exist.

## Bad Day Detector

The current detector uses signals already available to the pipeline: hidden-risk levels, draw-risk levels, challenger disagreements, TRAP-level assessments, missing odds, skipped fixtures, and data warnings. It deliberately does not claim to detect derbies, European travel fatigue, late lineups, or other unavailable evidence. Those signals require reliable data integrations before they can be assessed.

A BAD or UNKNOWN day blocks slip generation. MIXED days remain eligible only for cautious review; this is not a guarantee of safety or success.

## Run locally

```bash
pip install -r requirements.txt
python -m pytest -v\npython prediction_autopsy_run.py\npython verify_evidence_vault.py
uvicorn main:app --reload
```

## API

- `GET /` — service status
- `GET /health` — health check
- `POST /football/analyze` — match analysis
- `POST /football/intelligence/analyze` — integrated football intelligence
- `POST /football/fixtures/validate` — validate and save a fixture
- `GET /football/fixtures` — list saved fixtures
- `GET /sports`, `GET /sports/coverage` — sport catalogue and honest coverage summary
- `GET /sports/competitions` — list/filter registered competitions
- `GET /sports/competitions/{competition_id}` — competition detail
- `GET /sports/{sport_id}` — sport and market catalogue
- `POST /sports/contracts/competition-mapping/validate` — validate provider competition mapping
- `POST /sports/contracts/event/validate` — validate a normalized event payload
- `POST /sports/contracts/market-quote/validate` — validate a sport-specific decimal-odds quote
- `GET /slips/football/automatic` — legacy 1X2 diagnostics only; automatic football 1X2 slip publication is retired
- `GET /slips/automatic` — generate unapproved cross-sport proposals from fresh stored winner and over/under markets across all 14 registered sports; only sports with qualifying provider data contribute candidates
- `GET /dashboard` — mobile-friendly multi-sport proposal dashboard with refresh, shortlist, candidate pool, and filter provenance
- `GET /sports/data/health` — inspect persisted event and odds storage health
- `GET /sports/data/coverage` — inspect observed provider coverage by competition
- `GET /sports/intelligence/events` — list upcoming/live fixtures with fresh bookmaker coverage, best prices, price movement, and market-implied consensus where safely calculable
- `GET /sports/intelligence/events/{event_id}` — inspect one event's market intelligence and data-quality diagnostics


## Provider coverage rotation

The scheduled TheRundown refresh runs five core snapshots (NBA, NHL, ATP, WTA and Bundesliga) every 15 minutes, then attempts one additional registered competition from a persisted secondary rotation. Secondary snapshots use the winner market and at most two fixtures. The existing daily and monthly Free-plan preflight can skip a secondary snapshot when quota is tight; it never bypasses the provider budget. Across cycles, the rotation visits the other registered competitions rather than permanently ignoring them. MoviOdds remains the separate all-sports board feed.

## Event-level market intelligence

The event-intelligence endpoints are descriptive market analysis, not a prediction engine. They report the latest event source, fresh/stale quote counts, complete bookmaker snapshots, best available prices, best-price advantage versus the median, and recent movement by bookmaker. No-vig probabilities are shown only when the outcome structure is safely normalizable and at least two complete bookmakers are available.

Overlapping double-chance markets, push-prone integer totals, incomplete outcome sets, stale quotes, and unsupported settlement structures are not presented as calibrated probabilities. The API keeps the best raw quote distinct from the best price among complete bookmaker snapshots; its leave-one-book-out reference edge is explicitly market-derived, not an independent forecast. The response always identifies the prediction status as unavailable/unvalidated until a model is registered and passes chronological out-of-sample validation. Event listings use round-robin sport ordering and stable as_of pagination; the builder fetches every available page rather than silently truncating the intelligence report to its first 25 events.

Example:

```text
GET /sports/intelligence/events?horizon_hours=72&max_quote_age_minutes=15&limit=100&offset=0
GET /sports/intelligence/events?horizon_hours=72&max_quote_age_minutes=15&limit=100&offset=100&as_of=<first-page-generated_at>
GET /sports/intelligence/events/{event_id}
```

## Data licensing and production readiness

See [data licensing and readiness](docs/data-licensing-and-readiness.md) for provider rights, current integration status, and the remaining production gates. The daily picks workflow is manual-only and requires locally supplied licensed fixtures and historical results; it now builds approved slip proposals after picks are generated. No automated bet placement is enabled.

## Validation

GitHub Actions runs the automated pytest suite on pushes and pull requests. Historical backtest results are not a promise of future performance; all model changes must be evaluated on time-ordered, unseen data before being trusted.


## Evidence Vault

Daily picks runs append a decision snapshot to a separate SQLite database (`sports_machine_evidence.sqlite3` by default). Each record includes the fixture, model version, probabilities, WIN MODE result, risk and trap assessments, odds, and local data-source references. Records are hash-chained so edits or changes to earlier records can be detected by `python verify_evidence_vault.py`.

The current local CSV feeds are explicitly recorded as **unconfirmed** because the pipeline does not yet retain authoritative provider and observation-time metadata. For deployment, configure `SPORTS_MACHINE_EVIDENCE_DB` to a durable storage path; an ephemeral container filesystem is not a durable evidence store.


## Results Tracker

The `results_tracker.py` module remains the simple home/draw/away tracker and distinguishes `SINGLE_SOURCE`, `MULTI_SOURCE_AGREEMENT`, `DISPUTED`, and `PENDING`. For multi-sport validation, the separate `sport_event_results` ledger stores append-only final-score observations keyed to the canonical event ID, provider event ID, competition and source. Exact score replays are idempotent; changed scores are retained as new observations and surfaced for review.


## Live Intelligence Monitor

The initial `live_intelligence_monitor.py` module validates externally supplied fixture updates, requires timezone-aware observation timestamps, applies category-specific freshness windows, deduplicates events, and emits explicit REVIEW, UNCONFIRMED, STALE, INFO, or NO_DATA alerts. Critical categories include lineups, injuries, suspensions, kickoff changes, and venue changes.

This is an assessment contract, not a connected live feed: `provider_connected` and `monitoring_active` remain false until a real provider adapter and scheduled ingestion are configured. A fresh event marked verified is only structurally traceable; source authority still requires independent provider validation. Alerts require human review and do not automatically alter predictions.

## Multi-sport result ingestion

The `sports_results_ingest.py` job discovers fixtures from a seven-day rolling window (up to 5,000 recent event observations), fetches ESPN scoreboards for mapped competitions, and records final scores only when the provider event matches a known fixture by canonical event ID or an exact team pair within six hours of kickoff. Ambiguous matches are skipped rather than guessed. Each report includes unmatched samples and reason counts so provider naming gaps can be audited. The scheduled workflow runs every six hours and after a successful production image build.

Initial ESPN result coverage includes mapped football competitions, NBA/WNBA, EuroLeague and NCAA basketball, NHL, MLB and NFL. ATP/WTA tennis and other competitions without a supported ESPN scoreboard mapping remain outside this first result-ingestion phase. Inspect coverage with `GET /sports/data/results/coverage` and one event with `GET /sports/data/results/{event_id}`.

These result observations are a foundation for chronological model backtesting, not proof of predictive advantage. A model remains unavailable/unvalidated until it is evaluated on time-ordered unseen data.

## Multi-sport slip generation

The `/slips/automatic` endpoint evaluates all registered sports against fresh stored event and bookmaker observations. It currently supports complete winner markets (including two-way and three-way outcomes) and matched over/under lines. It requires at least three bookmakers per candidate by default, checks quote freshness and snapshot consistency, selects at most one market per event, and prevents fixtures from repeating across the published proposal shortlist.

The response reports per-sport event, quote, candidate and proposal participation. Sports with no mapped provider data are explicitly reported as unavailable; the system never fabricates selections to force every sport into a slip. The proposal probabilities are no-vig bookmaker consensus, not independently validated model probabilities. Combined probabilities assume cross-event independence and are not certified. All proposals require human review; no bet placement is performed. The legacy football endpoint remains available for backward compatibility.

## Sports & Markets Intelligence Wing

The Sports & Markets Intelligence Wing is the platform's coverage-control layer. It provides a catalogue of sports, competitions, and sport-specific markets while keeping catalogue presence separate from actual data and model readiness.

Initial catalogue now includes 14 sport families:
- **Football:** major European leagues and UEFA competitions, selected African competitions including the Kenyan Premier League and CAF competitions, plus selected South American, North American, Asian and Middle Eastern leagues.
- **Basketball:** NBA, WNBA, EuroLeague and NCAA men's and women's basketball.
- **Tennis:** ATP, WTA and Grand Slam tournaments.
- **Baseball:** MLB.
- **Ice hockey:** NHL.
- **American football:** NFL.
- **Cricket:** IPL, Big Bash, Test matches, international T20, ODI and PSL.
- **Rugby league:** NRL and NRLW.
- **Rugby union:** Six Nations.
- **Handball:** Handball Bundesliga.
- **Aussie rules:** AFL and AFLW.
- **Lacrosse:** Premier Lacrosse League and NCAA Lacrosse.
- **MMA and boxing:** fight-winner market catalogues.

The initial implementation is in `sport_market_registry.py`. It exposes `get_sport`, `get_competition`, `list_competitions`, and `coverage_report`. Competitions with explicit The Odds API mappings are marked `configured` with `provider_mapped` data status and their mapped winner market. Unmapped competitions remain `planned` and `not_connected`. All mapped competitions still have `validation=not_tested`; configured does not mean live data is currently available or the model is validated.

### Readiness gates

A competition must progress through explicit evidence-backed states:
1. **planned** — catalogue entry only.
2. **configured** — provider mapping and schema checks are in place.
3. **historical_tested** — historical dataset passes quality checks and chronological evaluation has run.
4. **validated** — model passes documented out-of-sample quality gates with adequate sample size and coverage.
5. **live** — current provider ingestion, freshness monitoring, outage handling and operational checks are active.

A status must never be advanced merely because a competition appears in the catalogue. Market types are sport-specific; football markets must not be reused as basketball or tennis models. Each sport requires its own features, probability model, calibration, risk checks and evaluation methodology. Markets without suitable data or validation remain unavailable.

The registry remains a catalogue, not proof of model readiness. The Odds API provider sync now has explicit mappings for football plus basketball, American football, Aussie rules, boxing, cricket, handball, ice hockey, MMA, rugby league and rugby union. The provider discovery snapshot did not expose active keys for tennis, baseball or lacrosse, so those three registered sports remain visible in coverage but cannot contribute live proposals until another suitable provider is connected. Historical backfills, full multi-sport ingestion, sport-specific engines, market-level evaluation and production-grade monitoring remain separate work.


### API-Sports football league discovery

The API-Sports football adapter calls the account-scoped current-leagues endpoint and records league IDs, names, countries, and current season years in `api_sports_sync.json`. A reviewed set of 16 league mappings is configured from the live discovery response, including the Kenyan FKF Premier League. The first fixture attempt confirmed the account's free-plan restriction: current 2026/27 seasons are unavailable, while the provider error response permits seasons 2022–2024. The configured backfill therefore requests each full 2024 league season without the restricted Last/Next filters, and runs only on integration changes or manual dispatch, not on every scheduled refresh. A prior paced historical full-season run inserted 5,624 fixture observations across all 16 mapped competitions, with no per-league request errors; that run reported 74 requests remaining. A seven-second inter-request delay is enabled for this backfill. These are fixture observations, not proof of score/result completeness or model validation. A later provider run failed during league discovery before any API-Sports fixture calls (16 mappings were configured; zero new fixtures were inserted). The adapter now preserves a bounded, credential-safe provider error excerpt, and explicitly configured fixture mappings are no longer blocked by a discovery failure. That correction has passed the automated suite, but a fresh manual provider run is still needed to reveal the exact account/provider error and verify ingestion after the change.

### Provider-neutral data contracts and API

`sports_data_contracts.py` defines the first common ingestion boundary for external providers:
- Competition mapping checks the internal competition, sport identity, provider identifier and sport-specific market catalogue. Provider credentials are never accepted into the normalized mapping result.
- Event validation requires a known competition, matching sport, distinct participants, a recognized event state and timezone-aware start time.
- Market quote validation requires a known competition, a market belonging to that sport, a finite decimal price greater than 1, a provider identifier and timezone-aware capture time.

The contracts are exposed through the `/sports/contracts/*/validate` API routes, while the registry is exposed through `/sports`, `/sports/coverage` and `/sports/competitions`. These endpoints validate payload shape and internal consistency only. They do not prove that a provider is authoritative, that a feed is connected, that events are complete, or that odds are current. No provider credentials or live data source are configured by this work.

### Wing completion gates

The wing is not considered operational until each sport/competition/market has:
1. A selected provider with documented rights, coverage and service limits.
2. A tested provider adapter, stable external-ID mapping and credential handling outside source control.
3. Scheduled event/odds ingestion, freshness checks, retries, outage alerts and duplicate handling.
4. Historical data backfill with completeness, timestamp, participant and settlement-quality checks.
5. Sport- and market-specific models with chronological out-of-sample evaluation and calibration.
6. Prospective shadow operation, monitoring and documented promotion/rollback criteria.

Until those gates pass, registry entries remain `planned`; structurally valid payloads must not be described as verified data or validated predictions.


### Multi-sport observation storage

`sports_market_store.py` adds an append-only SQLite store for normalized event observations and market-price snapshots. Every stored observation must pass the provider-neutral contracts and include a provider plus a timezone-aware source observation/capture time. Exact replays are idempotently ignored; later observations remain separate so event changes and price movement are not overwritten.

Set `SPORTS_MARKET_DB` to a durable database path in deployment. The default local file is `sports_market_data.sqlite3`. This storage layer is not a provider adapter or a scheduled ingestion service. It deliberately has no unauthenticated public write endpoint; ingestion should be added behind controlled provider credentials and operational access controls.


Provider options are being evaluated separately from implementation. See [the multi-sport provider evaluation](docs/multi_sport_provider_evaluation.md) for documented coverage, limitations and approval gates. No provider has been connected or approved for production, and no paid subscription is assumed.


### The Odds API adapter (opt-in)

`the_odds_api.py` provides a read-only adapter for The Odds API v4. Set
`THE_ODDS_API_KEY` in the deployment environment to enable construction of the
client; never commit the key or expose it in logs. The adapter requires an
explicit provider sport key and internal competition mapping, normalizes
supported event and quote observations through the shared contracts, and
returns them for a controlled ingestion job to persist.

The adapter maps common h2h, spread and totals markets into the
platform's sport-specific catalogue. The scheduled workflow currently uses
16 provider-verified active football keys for fixture-only ingestion; it does
not request odds yet. The first credential-backed run received and persisted
201 fixture events across those 16 competitions. Repeated event snapshots are
idempotent. The combined GitHub Actions database artifact contained 5,825
event observations across 18 unique competitions and zero market-quote rows;
this artifact is not yet the deployed service's persistent database. Odds
ingestion remains disabled until market availability, quota costs, bookmaker
coverage and quote quality are reviewed. A successful API
response proves only that the provider returned data and the payload passed
structural validation; it does not validate predictions.


A one-shot runner is available as `ingest_odds.py`. It requires an explicit
provider sport key and internal competition ID, then appends normalized event
and quote observations to the configured SQLite store. Re-running the same
snapshot is idempotent. Example (with the key already exported as an
environment secret):

```bash
python ingest_odds.py --sport-key basketball_nba --competition-id nba --sport basketball --markets h2h,spreads
```

This is a manual ingestion command, not a scheduler or always-on monitor.
Before using it operationally, verify that the provider sport key maps to the
selected competition and that the account's plan includes the requested
markets and region.


### Provider snapshot quality gate

Before the one-shot ingestion runner writes a provider snapshot,
`sports_data_quality.py` checks that events exist, quote event IDs resolve,
timestamps are timezone-aware and not materially in the future, duplicate
event IDs are flagged, and quote freshness is within the configured window.
Snapshots with structural contradictions are rejected before persistence;
stale or incomplete snapshots are marked for review rather than silently
treated as clean. These checks assess payload quality, not provider
truthfulness or competition completeness.


### Live provider sport discovery

The Odds API adapter now supports account-aware discovery through
`TheOddsApi.list_sports()` and `GET /sports/providers/the-odds-api/sports`.
The endpoint requires `THE_ODDS_API_KEY` in the service environment and
returns the provider's sport keys and active status without exposing the
credential. These keys are deliberately labelled `unmapped`: discovering a
provider sport does not automatically prove that it corresponds to one of our
registered competitions. Each competition mapping still needs an explicit
audit before odds ingestion is enabled.

If no key is configured, the API returns HTTP 503 with a configuration
message. The scheduled workflow refreshes fixture feeds four times daily.
Temporary provider request failures are recorded per competition so other
mapped leagues can still sync; inspect workflow artifacts for exact counts
and errors. Credentials remain in GitHub Actions secrets and are never stored
in the repository.


### Second provider: API-Sports football fixtures

`api_sports_football.py` is a separate read-only fixture adapter for the
official API-Sports football API. It authenticates with the
`x-apisports-key` header, requests fixtures by provider league ID and season,
normalizes them into the common event contract, and stores observations through
the same append-only database. The scheduled workflow supports the
`API_SPORTS_KEY` secret and the optional
`API_SPORTS_FOOTBALL_MAPPINGS` repository variable. Each mapping contains
`competition_id`, `league_id`, and `season`; league IDs must be checked
against the provider's own league catalogue before enabling a mapping.

This connector currently covers football fixtures only. It does not imply that
other API-Sports products are subscribed, mapped, or connected. It is a second
provider source for football events, not yet an independently reconciled
multi-source truth layer. Provider keys and mappings must remain in GitHub
Secrets/Variables, never in source files.

### Fixture-first provider ingestion

The scheduled provider sync can ingest fixtures independently of odds using
The Odds API's documented per-sport events endpoint. This is important because
an event feed may be available even when a bookmaker has not posted a market.
Configure the optional repository variable `THE_ODDS_API_EVENT_MAPPINGS` as a
JSON array with `competition_id`, `sport`, and the exact
`provider_sport_key` returned by account-aware discovery. Example:

```json
[
  {
    "competition_id": "nba",
    "sport": "basketball",
    "provider_sport_key": "basketball_nba"
  }
]
```

Each mapping is checked against the provider's current active sport list and
the internal competition registry before fixture requests are made. Fixture
observations are stored even when no odds are available. The mapping does not
prove full league completeness; inspect the run report and verify actual event
coverage. The endpoint is provider data, not an independent second source.

### Controlled provider sync workflow

`provider_sync.py` performs account-aware sport discovery and can ingest only
explicitly mapped competitions. It checks each provider sport key against the
account's currently active sport catalogue, validates the internal competition
and sport-specific markets, applies the snapshot quality gate, and appends
observations to SQLite. It never guesses that a provider key represents an
internal competition.

The GitHub Actions workflow `.github/workflows/provider-sync.yml`
runs hourly at minute 17 UTC and also supports manual dispatch. It requires one GitHub Actions secret, `THE_ODDS_API_KEY`. An
optional repository variable, `THE_ODDS_API_MAPPINGS`, can hold a JSON array
of reviewed mappings. If the API key is absent, the scheduled run skips external requests and records
`not_configured`. If the key is present but the mappings variable is absent,
the run performs provider discovery only; it does not request odds. A
discovery-only run is not evidence that fixtures or odds were ingested. When
mappings are configured, the workflow requests odds for those mappings on each
hourly run, so provider quota usage depends on the number of mapped
competitions and requested markets. The mappings variable is configuration,
not a credential.

Each mapping contains `competition_id`, `sport`, `provider_sport_key`,
`markets` (internal market IDs), and `provider_markets` (provider market
keys). Example for a reviewed NBA mapping:

```json
[
  {
    "competition_id": "nba",
    "sport": "basketball",
    "provider_sport_key": "basketball_nba",
    "markets": ["moneyline", "spread", "game_totals"],
    "provider_markets": ["h2h", "spreads", "totals"]
  }
]
```

The example is a configuration shape, not a claim that every market is
available on every account or in every region. Provider discovery and
competition-level verification must happen before adding production mappings.
The workflow stores the SQLite database and per-run discovery/ingestion report
as downloadable run artifacts; this is hourly batch collection, not a
continuously mounted production database or a real-time live-score feed.


### Multi-sport data read API

After provider observations have been ingested, the API exposes read-only
inspection endpoints:

- `GET /sports/data/health` — event/quote counts, sports and competitions
  represented, and latest observation timestamps.
- `GET /sports/data/events/{event_id}/observations` — append-only event
  observation history (limit 1–1000).
- `GET /sports/data/events/{event_id}/quotes` — price history for an event,
  optionally filtered by internal market (limit 1–5000).

These endpoints expose stored provider observations; they do not imply that
the provider is currently reachable or that a prediction model is validated.


Odds quote records retain bookmaker identity and the market line point (for
example, a spread or total). This is essential for comparing prices from
different bookmakers and distinguishing lines such as -3.5 from -4.5.
Existing SQLite quote tables are migrated to the expanded schema on
initialization; old rows are retained with blank bookmaker/point metadata
because those details were not present in the legacy records.


- `GET /sports/data/coverage` — reports provider observations, markets,
  bookmakers, and latest timestamps for every registered competition. It
  distinguishes `NOT_CONNECTED`, `EVENTS_ONLY`, and `ODDS_AVAILABLE`
  without changing a competition's model-validation status.


### Odds movement intelligence

`market_movement.py` compares first and latest stored prices only when event,
provider, market, selection, bookmaker, and line point match. It reports shortening,
drifting, unchanged, or insufficient observations, plus raw implied-probability
movement. The API endpoint is
`GET /sports/data/events/{event_id}/movement`, with optional filters for
market, selection, bookmaker, and point. This is descriptive price history;
it does not claim sharp-money activity, value, or predictive edge.


### Trusted market-model validation gate

`market_model_registry.py` is the server-side allowlist for market models that
have passed validation. Candidate requests cannot make a model eligible merely
by sending `model_status: validated`; the model version must be registered
for the exact sport, competition, and market with a validation report, sample
size, and timezone-aware validation timestamp. The registry is intentionally
empty until a market model has passed chronological, out-of-sample validation.


The public candidate endpoint does not accept caller-supplied model probabilities
as trusted evidence. Internal model estimates are passed separately by
server-side code and are eligible only when their exact model version and
sport/competition/market scope appear in the trusted registry. Until a validated
model is registered and connected to that internal path, public candidate
requests remain excluded from probability-backed slip generation.


The first-pass combination/distribution optimizer is implemented as an internal
service in `multi_market_optimizer.py`, with bounded search and explicit
cross-event independence assumptions. Its public API route intentionally
returns HTTP 503 until trusted candidate persistence and API authentication
are available; callers cannot submit fabricated eligible candidates and
receive proposal outputs.


### Versioned slip proposal review store

`slip_proposal_store.py` provides an append-only SQLite record for optimizer
proposals and user decisions. Each proposal version stores its objective,
optimizer version, full output snapshot, and SHA-256 integrity hash. Approvals
and rejections are separate immutable decision records. Editing or regenerating
a proposal supersedes the previous version and creates a fresh version that
requires a new approval. The store has no bookmaker submission or staking
functionality. It remains an internal service until authentication and a
trusted candidate repository are connected.


`market_proposal_pipeline.py` connects the trusted internal model-estimate path,
market candidate eligibility, the bounded combine/distribute optimizer, and
the append-only proposal store. It stores a proposal only when at least one
qualifying slip exists; absent validated model outputs or impossible
objectives produce no stored proposal. The pipeline is internal-only and
requires server-side model estimates.


Each stored proposal also includes the evaluated candidate snapshots: event
identity, market/selection, line point, provider/bookmaker, odds, quote capture
time, model version, model probability, freshness, eligibility, and exclusion
reasons. This preserves the inputs needed to review and reproduce why a leg
was or was not considered.


### Protected provider ingestion bridge

The provider-sync workflow can now push its normalized event observations into the deployed API through `POST /sports/data/ingest/events`. The endpoint is disabled unless the server has `SPORTS_MACHINE_INGEST_TOKEN` configured, requires the matching Bearer token, accepts at most 250 validated events per request, and commits each batch atomically. Exact replays are ignored by the append-only store.

To enable the bridge:

1. Generate a long random token outside the repository. Do not paste it into chat or commit it.
2. Add the same token as the Render environment variable `SPORTS_MACHINE_INGEST_TOKEN`.
3. Add it as the GitHub Actions repository secret `SPORTS_MACHINE_INGEST_TOKEN`.
4. Optionally set the GitHub Actions repository variable `SPORTS_MACHINE_API_URL` to the deployed API base URL. The workflow default is `https://sports-machine-3.onrender.com`.
5. Configure `SPORTS_MARKET_DB` on Render to a path backed by a persistent disk, then redeploy. A container's ordinary filesystem may be ephemeral; the ingestion endpoint alone does not make SQLite durable.

The workflow skips the push safely when the GitHub secret is absent. After configuration, manually run **Sports Machine Provider Sync** and verify `GET /sports/data/health` and `GET /sports/data/coverage` on the deployed API. Do not treat an artifact upload or a successful HTTP push as proof of durable storage until the deployment's persistent disk is confirmed. This bridge currently transfers event observations only; it does not create odds quotes or validate prediction models.


### Protected provider transfer

The scheduled provider workflow pushes normalized event observations and bookmaker market quotes separately to the deployed API using bounded, authenticated, idempotent batches. Configure `SPORTS_MACHINE_INGEST_TOKEN` as a GitHub Actions secret and the same value on the deployment; no credential is stored in the repository. API-Sports league-discovery errors are recorded in the run report and cause that provider's fixture requests to be skipped to protect quota; they do not prevent transfer from the other provider.


## Daily live football proposals

The deployed API exposes the live proposal endpoint directly:

- **Live proposals:** https://sports-machine-3.onrender.com/slips/football/automatic?horizon_hours=72
- **API documentation:** https://sports-machine-3.onrender.com/docs

The endpoint reads persisted provider events and bookmaker quotes and generates proposals on request. It does not place bets. Proposals require manual review and approval. Its probability figures are derived from bookmaker consensus; they are not independently validated model predictions, and combined probabilities assume leg independence.

The scheduled GitHub Actions provider-sync workflow also generates an automatic-football-slips artifact and includes the full proposal legs in the run summary. The artifact is a historical snapshot of that run; use the live API endpoint for a fresh calculation against currently stored quotes.

Current proposal filters require at least three bookmakers per event, quotes no older than six hours, a 72-hour kickoff horizon, and combined odds from 2.50 to 3.00. Ukrainian club names on the explicit exclusion list are filtered; this is a best-effort name-based exclusion, not a complete authoritative country registry.


### Multi-sport slip settlement ledger

The multi-sport slip builder now archives each full proposal as an immutable slip record,
including its event identity, sport, competition, kickoff, market, selection, and captured
decimal odds. Each slip is linked to the archived proposal snapshot. Replaying the same
snapshot is idempotent; attempting to reuse a slip ID with altered selections, odds, or
snapshot metadata is rejected.

Settlement is evidence-gated and append-only:

- `GET /slips/settlement` returns aggregate counts and win rate for fully settled slips.
- `GET /slips/settlement/{slip_id}` returns leg-by-leg status and evidence-source counts.
- `POST /slips/settlement/observations` accepts normalized leg outcomes from an authenticated
  trusted adapter. It requires `SPORTS_MACHINE_INGEST_TOKEN`, an HTTPS source URL,
  observation timestamp, source name, and evidence reference.

The authenticated adapter is responsible for mapping an authoritative event result to the
specific market selection and attesting that the cited evidence supports the outcome.
This endpoint does not itself fetch or independently verify third-party results. A missing
result remains pending; conflicting outcomes quarantine the slip as disputed; void legs
remain in policy review. Only fully verified all-won and all-lost slips enter the settled
win-rate denominator. Win rate is not ROI or proof of profitability.

The opt-in ESPN adapter below currently covers only its explicitly mapped leagues and
supported winner markets. Other sports and markets remain pending until a separately tested
provider adapter is added. Do not manually label outcomes as verified without checking the
cited source and market settlement rules.


#### ESPN winner-market settlement adapter

An opt-in authenticated endpoint can fetch a mapped ESPN scoreboard and settle supported
winner legs against the immutable slip ledger:

`POST /slips/settlement/espn/{sport_key}?days_from=3`

Supply `Authorization: Bearer $SPORTS_MACHINE_INGEST_TOKEN`. The endpoint is disabled
until that secret is configured and accepts only explicit keys in `ESPN_LEAGUES`.
It fetches the public ESPN scoreboard at request time; no scheduled job is enabled by
this code change.

The adapter supports `moneyline`, `match_winner`, `fight_winner`, football `1x2`, and
`draw_no_bet` legs where both participant names match ESPN exactly, the competition
matches the explicit sport-key mapping, and kickoff times are within six hours. It
requires exactly one completed event match. Football 1X2 draws settle as draws and
draw-no-bet ties are recorded as void for bookmaker-policy review. Soccer events marked
after extra time or penalties are quarantined. Incomplete events, unmatched or ambiguous
events, spreads, totals, props, and other market types remain unsettled for manual review
or a market-specific adapter. It compares the selected team
to the winning team by name, not assumed home/away ordering.

This is a single-source ESPN scoreboard observation, not independent multi-source
confirmation. Review source quality and bookmaker settlement rules before relying on
any outcome. No result-feed scheduler or automated Telegram publication is enabled.


#### Settled performance and calibration report

`GET /slips/settlement` reports only immutable ledger records. Fully settled WON/LOST slips
are scored at a one-unit stake using the stored decimal odds: gross return, net units and
ROI are calculated from the actual recorded prices. Pending, disputed and void-review
slips are excluded. This unit-stake ROI is not a projection and does not include fees,
limits or bookmaker settlement adjustments.

The report also includes a Kenya-local daily mission scorecard. It counts only slips
generated on the current Africa/Nairobi date and only fully settled WON slips toward the
ten-win target; pending, disputed, void-review and losing slips never count as wins. The
target is a discipline scorecard, not a promise or a reason to weaken selection gates.

It also groups settled slip outcomes by leg count (for later two-leg versus
three-leg comparison) and settled leg outcomes by sport, competition and market.
Brier score and log loss are shown only where a valid stored market-consensus probability
exists. Those probability fields are explicitly unvalidated market proxies, so these
metrics are diagnostics, not proof of model calibration. No structure is declared better
without adequate chronological out-of-sample settled evidence.


ESPN scoreboard mappings also include MLB and WNBA. These are feed mappings only; no
live-feed validation or model-performance claim is implied. Tennis, cricket, rugby, handball,
Aussie rules, lacrosse, MMA and boxing do not yet have an automated adapter in this ledger.


#### The Odds API score settlement adapter

For broader configured competition coverage, an additional opt-in endpoint is available:

`POST /slips/settlement/odds-api/{competition_id}?days_from=3`

It requires both `SPORTS_MACHINE_INGEST_TOKEN` and an explicit JSON
`THE_ODDS_API_MAPPINGS` environment variable. The selected mapping must identify a
registered competition, sport and provider sport key. The endpoint makes a live
The Odds API scores request when called, so each manual invocation may consume provider
quota. It is not scheduled by this code change.

The adapter requires exact event/team identity and kickoff within six hours, and uses
the existing deterministic score-market rules for supported winner, spread, totals,
double-chance and BTTS markets. Pushes are recorded as void for bookmaker-policy review.
Missing/ambiguous scores, tied two-way moneyline results and unsupported score formats
remain pending. This is a single-provider score observation, not independent
multi-source confirmation. It does not settle player props or other markets whose rules
cannot be derived safely from the final score.


#### Production readiness and durable storage

`GET /slips/settlement/readiness` reports whether the ingestion token, explicit
The Odds API mapping, provider key and a PostgreSQL URL are configured. It does not
test connectivity or make provider requests.

The current `render.yaml` declares only the web service; it does not provision a
PostgreSQL database or persistent disk. Before relying on settlement history in Render,
configure `SPORTS_MARKET_DATABASE_URL` or `DATABASE_URL` to a durable PostgreSQL
database. Without one, the adapter falls back to local SQLite, which must not be treated
as durable across Render restarts/redeploys. No paid Render resource or deployment is
created by this PR.
