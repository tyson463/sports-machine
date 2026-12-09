# Provider fallback and quota-resilience plan

## Current verified position

- The Odds API remains the primary multi-sport odds adapter. Its free account has exhausted the current 500-credit allowance; the monthly reset is 1 January 2027 at 00:00 UTC based on the account information supplied by the owner.
- API-Sports is already wired as a football fixture-only integration. It does not currently provide odds to the multi-sport slip evaluator. Its workflow requires API_SPORTS_KEY and a dedicated egress proxy secret.
- Multi-sport slip generation requires valid, fresh bookmaker odds. Fixture-only data must never be substituted for odds or represented as a betting proposal.

## Quota guard implemented

The Odds API adapter now records x-requests-remaining from provider responses. When account-aware /sports discovery reports zero credits, the sync skips every mapped odds request. If a successful odds request consumes the last credit, subsequent mappings are skipped. The sync report exposes remaining quota and quota_exhausted state. This prevents scheduled runs from issuing dozens of predictable failed requests after quota exhaustion.

## Candidate second odds provider: OddsPapi

Official documentation describes a v4 REST API with sport/tournament discovery, fixture-level odds, bookmaker and market identifiers, and a free pre-match tier. Its published free tier is 250 requests/month across listed sports and bookmakers. It may be a useful independent odds source, subject to an actual account test.

Implementation sequence:
1. Create an account and store ODDSPAPI_API_KEY only as a GitHub Actions secret.
2. Discover sports, tournaments, bookmakers, markets and upcoming fixtures; save a versioned mapping report before ingestion.
3. Confirm target competition coverage and timestamps for target leagues, including East African relevance where available.
4. Normalize only explicitly mapped winner and totals markets into the shared contract; retain source bookmaker, line/point, and observed timestamp.
5. Add provider-specific quota tracking, bounded requests, retry/backoff, duplicate-event reconciliation and freshness tests.
6. Run shadow ingestion beside The Odds API when its quota resets; compare event matching, bookmaker breadth, market coverage and timestamp freshness before enabling fallback proposals.

## Safety gates

- Never manufacture odds from fixture or score feeds.
- Never combine stale quotes with fresh quotes as though they were one current market snapshot.
- Require event identity, market identity, outcome/line matching, bookmaker and timestamp validation before consensus aggregation.
- Provider outages or quota exhaustion should mark the provider unavailable, not make the slip engine relax freshness or probability thresholds.
- Do not redistribute provider data to paying customers until commercial/redistribution terms are confirmed in writing. OddsPapi's published terms prohibit reselling, repackaging or redistributing its data as a standalone product; obtain written clarification for a premium analytics service before using it commercially.

## References

- OddsPapi v4 documentation: https://oddspapi.io/en/docs
- OddsPapi free plan and FAQ: https://oddspapi.io/en/faq
- OddsPapi terms: https://oddspapi.io/us/legal/terms
- The Odds API v4 documentation: https://the-odds-api.com/liveapi/guides/v4/
