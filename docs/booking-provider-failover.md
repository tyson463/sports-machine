# Booking-code provider failover

## Current routing

The Telegram publisher attempts providers in this order:
1. Manage Bet Codes / FanSport, using `FANSPORT_MBC_API_KEY`.
2. MyBetCode, using `MYBETCODE_API_KEY`, if the first provider fails.

A code is included only after provider load-back confirms it is valid and contains exactly three selections. A provider failure is recorded and the next provider is attempted. The publisher still requires a verified code when `REQUIRE_VERIFIED_BOOKING_CODE=true`.

## MyBetCode adapter limits

- The adapter currently supports football only.
- Supported internal markets are full-time 1X2, double chance, draw-no-bet, full-time totals, and both-teams-to-score.
- Default destination order is SportyBet Kenya, BangBet, then NairaBet. Override with `MYBETCODE_BOOKMAKERS`.
- It does not silently omit unmatched selections. `skip_unresolved=false` is mandatory and load-back must report exactly three selections.
- The adapter has been tested with mocked API responses only. No live MyBetCode key or live booking-code result has been verified.
- The published free API tier is limited to 5 requests/day and 50/month, test-mode keys only. Live code generation requires a plan that enables live keys. Each generation and load-back lookup consumes request quota.
- MyBetCode's published free API tier is test-mode only. A live key requires a plan that enables live keys. Do not assume a free test key can publish a live customer booking code.

## Credits and quotas are not interchangeable

A bookmaker is the destination where a code is intended to load. A booking-code API provider is the service that performs the generation and charges its own credits or request quota. Switching FanSport to another bookmaker inside the same Manage Bet Codes account does not replenish that account's API credits. A true quota fallback requires a separate provider account/key and its own remaining quota.

## Safety and commercial checks

- No customer credentials, wallet access, stake placement or payment handling.
- Do not treat an HTTP success alone as proof: require valid code load-back and exact selection count.
- Never accept partial codes or silently changed odds/selections.
- Confirm each provider's terms allow commercial use and redistribution of generated booking codes before paid rollout.
- Keep provider API keys in GitHub Actions secrets only.
