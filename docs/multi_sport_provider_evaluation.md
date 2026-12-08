# Multi-Sport Provider Evaluation

**Reviewed:** 2026-12-08  
**Decision status:** Evaluation only; no provider has been connected or approved for production.

## Requirements

A provider candidate must be assessed separately for:
- event schedules, IDs, participants and event-state updates;
- historical results and statistics suitable for model training;
- current odds/markets and timestamped price history;
- competition-level coverage, including the exact competitions in our registry;
- rate limits, latency, uptime, data rights, redistribution rights and commercial terms;
- stable identifiers, change notifications, support and outage behaviour.

A provider's sport-level marketing claim is not proof that every competition or market is covered. Coverage must be verified per competition, season, endpoint and market.

## Candidates

### API-Football / API-Sports — football specialist

Published pricing lists a free plan with 100 requests/day and endpoints including fixtures, standings, head-to-head, events, lineups, injuries, statistics and odds. Its coverage page lists more than 1,200 leagues and cups, but detailed feature coverage varies by competition and season. The documentation states pre-match odds are available 1–14 days before fixtures, updated about every three hours, with only seven days of odds history.

- Strength: broad football competition catalogue and football-specific match data.
- Limitation: not a multi-sport solution; request limits and odds-history depth matter.
- Sources: https://www.api-football.com/pricing/ ; https://www.api-football.com/coverage/ ; https://www.api-football.com/documentation-v3

### The Odds API — multi-sport odds specialist

The published sports list spans football/soccer, basketball, tennis, baseball, ice hockey and American football, among other sports. The provider documents event listings, scores and odds endpoints. Its historical odds archive is paid; featured-market snapshots extend back to June 2020, with five- or ten-minute snapshot intervals depending on date.

A current pricing page advertises a free tier limited to NBA and MLB, and paid tiers for broader sports and markets. Confirm the applicable account domain, current pricing, country/bookmaker coverage and actual competition/market access before committing.

- Strength: one integration for odds across several sports; historical odds can support market-movement research.
- Limitation: odds coverage is not a substitute for deep player/team performance data; historical odds require paid access.
- Sources: https://theoddsapi.com/pricing ; https://the-odds-api.com/sports-odds-data/sports-apis ; https://the-odds-api.com/liveapi/guides/v4/ ; https://the-odds-api.com/historical-odds-data/

### Sportradar — broad, deeper multi-sport data candidate

Sportradar advertises 80+ sports and 500+ leagues, with sport- and league-specific APIs. Its developer documentation describes 30-day trials, normally with a 1,000-request rolling 30-day quota and 1 query/second for trial products; not every product, including some odds products, is self-service trialable. Production terms and prices require product-level confirmation.

- Strength: broad coverage and deeper sport-specific feeds for major competitions.
- Limitation: product-by-product access, trial quotas and commercial pricing make it unsuitable to assume as a free permanent feed.
- Sources: https://docs.sportradar.com/resources/sports-data-api ; https://developer.sportradar.com/getting-started/docs/your-account ; https://developer.sportradar.com/getting-started/docs/authentication

## Provisional integration strategy

1. Keep the internal event, competition and market contracts provider-neutral.
2. Use a football-specialist provider for football schedules, standings, team/player information and results if a coverage audit confirms the required leagues.
3. Use a separate multi-sport odds provider for supported markets, without assuming it supplies all performance statistics.
4. Add a deeper multi-sport data provider only after a competition-level trial proves material value and its commercial terms are understood.
5. Never merge two feeds by team names alone. Maintain provider-specific external IDs and an audited crosswalk.
6. Preserve every observation with provider, external ID, observed/captured timestamp and raw-source reference; retain quote history rather than overwriting it.
7. Mark each competition/market unavailable until coverage, historical depth, quality and rights are verified.

## Approval gates before credentials or spend

- Verify terms permit the intended internal analysis and any planned commercial display or redistribution.
- Test a representative sample of competitions and markets in each sport.
- Measure missing fixtures, duplicate events, timestamp drift, update delay, odds freshness and API quota consumption.
- Run the adapter in shadow mode and compare results against a second source where possible.
- Record the provider, plan, quota, limitations and review date in configuration.
- No paid subscription or production credential is assumed by this evaluation.
