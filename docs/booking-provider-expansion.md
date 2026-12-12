# Booking provider expansion

## Purpose

Sports Machine supports multiple booking-code engines without confusing bookmaker
destinations or code-conversion services with independent booking capacity.

## Current registry

| Integration | Role | Independence group | Current limitation |
|---|---|---|---|
| Manage Bet Codes (used by the FanSport adapter) | Booking engine | manage_bet_codes | Shared backend; successful booking costs credits |
| MyBetCode | Booking engine | mybetcode | Current adapter supports football and basketball |
| BetPawa Direct Kenya | Planned | — | No verified independent adapter; disabled pending permission and verification |
| SportyBet Direct Kenya | Planned | — | No verified independent adapter; disabled pending regional/API verification |
| ArgBet to Melbet | Conversion only | argbet | Not an independent booking engine |

## Safety rules

1. Registration does not activate a provider.
2. Booking engines require an explicit enable flag and credentials.
3. Capability matching is strict; unsupported sports are skipped.
4. Provider health, quota, price, and rate-limit checks must run before a booking write.
5. A code is publishable only after bookmaker-side load-back verifies every requested selection.
6. An ambiguous write or failed load-back stops rotation to another provider for that slip.
7. No credit purchase or paid booking attempt is authorised by this registry.
8. Do not treat multiple API keys for one service as independent providers.
9. Do not treat a bookmaker destination or conversion route as an independent booking engine.

## Next integration contract

Each new adapter must implement a common interface for:
- read-only health and quota status;
- supported bookmaker destinations, sports, and markets;
- preflight affordability and rate-limit checks;
- one explicit booking write;
- bookmaker-side load-back verification;
- normalized result/error categories, including retryable vs ambiguous writes.

The provider orchestrator should choose only healthy, configured, capable providers,
apply persisted cooldowns, and stop on ambiguous outcomes. It must not place bets.

## Kenya and commercial readiness

Before enabling direct bookmaker integrations or paid distribution, verify the
provider's official API documentation, Kenya availability, licensing/permissions,
terms for automated code creation, pricing, rate limits, and support for code
verification. Obtain qualified Kenyan legal review for the proposed commercial
product and its gambling-related functionality.


## Read-only readiness report

The API endpoint `GET /booking-providers/readiness` reports local booking-engine
configuration and declared sport capabilities. An optional comma-separated
`sport` query parameter filters capability assessment, for example
`?sport=football,basketball`.

This endpoint is intentionally static:
- it makes zero external provider requests;
- it does not call quota or usage endpoints;
- it does not reveal credential values;
- live health and affordability are reported as `not_checked`;
- it never authorizes a booking write, even when credentials and the write
  feature flag are configured.

Manage Bet Codes documents a cost of two credits for a successful booking.
The report exposes that known minimum but does not claim that the current
balance is sufficient. MyBetCode usage/limit probes are not called because
authenticated requests consume provider quota. Any future live preflight
must be separately authorised and must preserve the no-write boundary.


The readiness endpoint's sport result is an allowlist check only. It is not
proof that a particular market, bookmaker destination, fixture, participant,
line, or selection can be resolved. Those remain provider-specific checks in
the booking adapter and must be validated against current provider responses
before a booking-code write is considered.
