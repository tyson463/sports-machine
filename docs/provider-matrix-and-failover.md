# Sports Machine: provider matrix and active-active failover

Last reviewed: 10 December 2026.

This document separates odds-data feeds from bookmaker booking-code providers. An odds-data provider supplies fixtures, markets and prices; it does not automatically create a booking code for FanSport or another bookmaker.

## Current repository position

| Provider | Repository state | Role / limitation |
|---|---|---|
| The Odds API | Adapter and sync workflow exist | Multi-sport odds. Current free allowance is exhausted; do not call until quota resets or plan changes. |
| OddsPapi | Adapter and sync workflow exist | Broad pre-match odds. Current free allowance is exhausted. Its terms prohibit standalone resale/repackaging; obtain written commercial-use clarification before exposing its data in a paid product. |
| API-Sports / API-Football | Fixture adapter exists | Odds endpoint is not yet integrated into the quote pipeline. Pre-match odds are refreshed about every 3 hours, available 1–14 days before kickoff, with 7-day history; not a replacement for a 15-minute freshness feed unless source timestamps pass the existing gate. |
| Sportmonks | Free-plan discovery probe exists | Football-only integration; odds adapter and ingestion path are not yet enabled. |

## Candidate providers to evaluate

| Provider | Publicly documented offer | Fit for Sports Machine | Next gate |
|---|---|---|---|
| Sportmonks | Football coverage across 2,200+ leagues; Starter from €29/month for 5 leagues; Odds & Predictions add-on from €15/month with 50+ bookmakers and 150+ markets. | Strong football-first candidate; one normalized feed for fixtures, stats and odds. | Verify target leagues, bookmakers, timestamps, plan entitlements and commercial redistribution rights with a trial account. |
| API-Football (API-Sports) | Free: 100 requests/day; Pro: $19/month for 7,500/day; Ultra: $29 for 75,000/day; Mega: $39 for 150,000/day. Pre-match odds update about every 3 hours and have 7-day history. | Low-cost football backup and useful fixture/statistics source; not a high-frequency primary odds feed. | Extend existing adapter, inspect league coverage.odds, verify bookmaker depth and source update timestamps before enabling slip eligibility. |
| SportsGameOdds | Free Amateur: 2,500 objects/month, 10 requests/minute, 10-minute update frequency, 8 leagues and 9 bookmakers. Rookie: $99/month, 100k objects, 17 leagues, 77 bookmakers, 3-minute updates. Pro: $299/month, unlimited objects, 53 leagues, 82 bookmakers, sub-minute updates. | Good multi-sport alternative, but published league/bookmaker emphasis is US-centric; international soccer coverage must be tested. | Create a free test account; inspect football leagues and bookmakers relevant to target regions before purchase. |
| Goalserve | Quote-based; advertises 25+ sports, 30+ bookmakers, 100+ markets; pre-match updates about every 30 seconds and live updates about every second, with WebSocket/push options. | Strong high-frequency multi-sport candidate; likely a commercial/enterprise conversation. | Request a written quote, sample feed and rights for a commercial analytics product. |
| iSports API | Football odds, historical opening/closing prices and configurable subscription plans; pricing varies by sport and module. | Possible football backup; odds format and bookmaker coverage need normalization. | Request trial/sample data, source timestamps, decimal-odds conversion checks, rate limits and commercial-use terms. |
| Highlightly | 950+ football leagues across 170+ countries; odds are not available on Basic/Free. Documentation describes pre-match refresh multiple times daily and live odds every 10 minutes. | Useful supplementary football data, but low refresh cadence makes it unsuitable as the only source for strict fresh-odds slips. | Confirm paid odds access, target bookmaker coverage and actual timestamp behavior. |
| football-data.org | Optional pre-match 1X2 odds add-on reported for 40 competitions; limited market depth. | Narrow, potentially low-cost 1X2-only backup. | Confirm current official price, bookmaker/source coverage and usage rights before implementation. |
| Arbifold | Public API docs and free metadata/usage endpoints; strong Australian bookmaker focus, with 45 bookmakers and 112 Australian brands described in its docs. | Secondary multi-sport source only if its bookmaker coverage matches our target markets. | Use free metadata endpoints to audit bookmakers and leagues; do not assume Kenyan bookmaker coverage. |
| Sportradar / Stats Perform / Data Sports Group | Enterprise sports data products; pricing and commercial terms are quote-based. | Longer-term enterprise-grade options, not the first low-cost integrations. | Request sales demos and written licensing terms after product-market validation. |

## Active-active collection and failover design

1. Run all enabled providers in parallel for their approved competition/market mappings. A provider is enabled only when its credential is present, the account is entitled to the endpoint, and its commercial terms allow the intended use.
2. Maintain an independent quota ledger per provider and endpoint. Read response headers or account-usage endpoints; reserve a safety buffer rather than spending the final request.
3. Use provider health states: healthy, degraded, rate_limited, quota_exhausted, unauthorized, coverage_missing, and disabled.
4. Fail over by competition + market, not globally. If one source is exhausted or returns 429/5xx, route that market to another provider that has verified coverage. Keep collecting from healthy providers.
5. Preserve source provenance: provider, external fixture ID, bookmaker, market, line, price, provider update timestamp, fetch timestamp, and quota snapshot.
6. Normalize and reconcile before aggregation. Match event identity, bookmaker, market, outcome and line; deduplicate cloned price vectors and never combine incompatible lines.
7. Keep the existing freshness gate. A fallback source must pass the same source-timestamp freshness and quality checks. Do not relabel an old price with the current fetch time.
8. Do not let fixture-only providers masquerade as odds providers. A fixture or prediction response is not a bookmaker quote.
9. Separate odds-feed failover from booking-code failover. FanSport and other booking-code providers have their own account credits, APIs and authorization requirements.
10. Audit data licensing before commercial redistribution. API access does not automatically grant rights to resell, repackage or redistribute raw odds.

## Recommended connection order

1. Keep The Odds API and OddsPapi adapters in the pool, but leave exhausted sources quota-guarded.
2. Extend API-Football only as a lower-frequency football odds source after confirming account entitlement and source timestamps.
3. Trial Sportmonks as the primary football data candidate, beginning with a small set of leagues and the odds add-on.
4. Trial SportsGameOdds for multi-sport breadth, especially basketball and US sports, after checking soccer coverage.
5. Request Goalserve and iSports sample feeds and commercial quotes before committing to paid plans.
6. Add Highlightly and football-data.org only where their refresh cadence and limited market coverage provide incremental value.

## Safety rules

- No provider is considered connected because its adapter file exists; require a successful authenticated probe and a persisted, validated sample.
- No paid plan, deposit, or subscription should be purchased automatically.
- No provider may bypass the 15-minute production freshness gate for automatic slip publishing.
- If every provider for a required market is unavailable, report no_fresh_provider_data and publish nothing.


## Production remediation status — 10 December 2026

### Database work completed
- Enabled and verified `pg_stat_statements` version 1.12 on the production Neon branch.
- Created and verified `idx_sport_quotes_sport_captured_at` on `sport_market_quotes(sport, captured_at)` in production.
- Re-ran the representative fresh-quote query plan. PostgreSQL now selects `idx_sport_quotes_sport_captured_at`; the previous plan used `idx_sport_quotes_event_market_time`.
- The project usage snapshot still reports 4,667,415,875 bytes of proxy data transfer for the current billing period. Index creation does not reverse already-consumed transfer. Re-measure after normal scheduled runs.

### Provider activation blockers
- The Odds API: adapter exists, but account allowance is exhausted; leave disabled until reset or a plan is deliberately enabled.
- OddsPapi: adapter exists, but its free monthly quota is exhausted; do not spend additional calls. Commercial redistribution permission also remains unresolved.
- API-Sports: current integration is fixture-only. It cannot be treated as an odds fallback until an odds endpoint adapter, normalized quote ingestion, timestamp validation and market mapping tests are completed. The scheduled workflow also expects an egress proxy for this integration.
- Sportmonks: only a read-only free-plan discovery probe exists. An odds add-on entitlement and authenticated token are required before building and validating an odds adapter.
- SportsGameOdds, Goalserve, iSports, Highlightly, football-data.org and Arbifold: candidates only; no authenticated production adapters or account entitlements have been verified.
- FanSport: bookmaker booking-code capability is separate from odds feeds. No authorized booking-code API or account-credit API has been verified here.

### Activation gates (must pass per provider)
1. Credential present in GitHub Actions / Render secrets; never commit or print it.
2. Authenticated, low-cost metadata probe succeeds and quota is recorded.
3. Explicit competition, market and bookmaker mapping is approved.
4. Sample quote passes schema, event identity, bookmaker, line, decimal-price and source-timestamp validation.
5. Commercial usage/redistribution terms are reviewed.
6. Shadow ingestion is compared against the existing feed; only then can the source be enabled for automatic selection.

### Important operational limitation
Provider sync currently runs as a controlled scheduled/manual workflow. Do not claim active-active continuous collection or automatic provider failover until independent provider jobs, a shared durable quota/health ledger, and per-market fallback selection have been deployed and tested. Provider adapters and a candidate list alone do not constitute live failover.
