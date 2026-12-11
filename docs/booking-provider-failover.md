# Booking-code provider failover

## Current runtime routing

The Telegram publisher attempts verified-code routes in this order:

1. **BetPawa Direct Kenya**, only when `BETPAWA_DIRECT_BOOKING_ENABLED=true`. It is opt-in and enters a persistent cooldown after an ambiguous/unverified booking write so the system does not blindly duplicate a write.
2. **SportyBet Direct Kenya**, only when `SPORTYBET_DIRECT_BOOKING_ENABLED=true`.
3. **Manage Bet Codes / FanSport**, rotating the independently configured `FANSPORT_MBC_API_KEY` and `FANSPORT_MBC_API_KEYS` credentials.
4. **MyBetCode**, rotating the independently configured `MYBETCODE_API_KEY` and `MYBETCODE_API_KEYS` credentials if the earlier route did not return a verified code.

A route is accepted only when it returns a code that passes its adapter's load-back verification. The publisher requires exactly three retained selections and rejects partial or silently changed slips. A provider failure is recorded and the next independent route is attempted where safe. The publisher still requires a verified code when `REQUIRE_VERIFIED_BOOKING_CODE=true`.

## Provider credits versus bookmaker destinations

These are different resources:

- A **bookmaker** is the destination where a share code is intended to load (for example FanSport, SportyBet Kenya, BetPawa, BangBet or another supported destination).
- A **booking-code provider** is the API/service that searches, resolves and generates the code, and may charge its own credits, requests or subscription quota.
- A second bookmaker destination under the same booking-code API does **not** replenish the API provider's credits.
- A genuine quota fallback requires another independently authorised booking route or a separate provider account/key with its own available quota.

The publisher can rotate multiple independent API keys for Manage Bet Codes and MyBetCode. It also has direct BetPawa and SportyBet routes behind explicit feature flags. A destination is not considered a fallback unless the corresponding route can generate and verify a complete code.

## MyBetCode adapter limits

- The adapter currently supports football and basketball only.
- Supported internal football markets include full-time 1X2, double chance, draw-no-bet, full-time totals, and both-teams-to-score; basketball support is limited to its mapped moneyline and totals markets.
- Default destination order is SportyBet Kenya, BangBet, then NairaBet. Override with `MYBETCODE_BOOKMAKERS`.
- It does not silently omit unmatched selections. `skip_unresolved=false` is mandatory and load-back must report exactly three selections.
- The adapter has been tested with mocked API responses only. No live MyBetCode key or live booking-code result has been verified.
- The published free API tier is limited to 5 requests/day and 50/month, test-mode keys only. Live code generation requires a plan that enables live keys. Each generation and load-back lookup consumes request quota.
- Do not assume a free test key can publish a live customer booking code.

## Reliability and commercial gates

- No customer credentials, wallet access, stake placement or payment handling.
- Do not treat an HTTP success alone as proof: require valid code load-back and exact selection count.
- Never accept partial codes or silently changed odds/selections.
- A timeout after a booking write is ambiguous. Do not blindly repeat the same write; use provider-specific cooldown/reconciliation before retrying.
- Provider keys remain in GitHub Actions secrets only and must never be committed.
- Confirm each provider's terms allow commercial use and redistribution of generated booking codes before paid rollout.


## Current live verification and authorization status — 11 December 2026

- The continuous football pipeline generated one exact-three-fixture proposal, created one code through the SportyBet Direct adapter, and Telegram confirmed delivery. The publication ledger records the route as `SportyBet Direct (unofficial endpoint)`.
- This proves the current adapter path worked for one run; it does **not** establish an official SportyBet API partnership, permission for automated use, stable availability, or commercial redistribution rights. Keep this route classified as experimental until written authorization or official API documentation confirms the intended use.
- BetPawa Direct Kenya remains disabled. Do not enable it until written operator authorization and a safe, supported integration path are confirmed.
- Manage Bet Codes / FanSport is a third-party booking-code API destination, not proof of an official FanSport bookmaker API relationship. Confirm both the service's commercial terms and the destination bookmaker's permission before paid rollout.
- Keep `REQUIRE_VERIFIED_BOOKING_CODE=true`. No unverified code, partial slip, or research-only proposal should enter the customer booking-code channel.
