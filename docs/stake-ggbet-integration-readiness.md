# Stake and GG.BET integration readiness

## Stake

- The documented Stake Sportsbook API is read-only: sports, tournaments, matches and props.
- The adapter in `stake_sportsbook.py` implements those GET routes and reads only `SPORTSBOOK_API_KEY`.
- It never accepts a Stake session cookie, account token, wallet credential, or bet-placement request.
- The public documentation says unauthenticated calls are limited to 4/hour and an affiliate-issued API key raises the limit. A key is optional for the initial read-only probe.
- This is an odds/fixture discovery adapter, not a booking-code generator.
- Manage Bet Codes currently documents Stake as source-only; it cannot mint or receive converted codes there. Do not label Stake a working code provider.

## GG.BET

- No official public booking-code creation API or verified free code-generation endpoint was identified during this implementation.
- Do not invent undocumented endpoints, automate a logged-in browser, or claim that an API-key-only route exists.
- Keep GG.BET disabled as a booking-code provider until a documented API or an independently verified conversion provider explicitly lists it with source/target capability.
- Once such a provider is confirmed, add its exact platform ID and capability checks before enabling it in the generic authenticated `POST /booking-codes/convert` route.

## Activation gates

1. Add only a user-issued API key to GitHub Actions/Render secrets; never commit it.
2. Run a read-only metadata probe first.
3. Confirm the actual supported country/site and fixture/market coverage.
4. For booking codes, require one successful creation or conversion and exact load-back verification of every leg.
5. No paid credits, subscriptions, deposits, wager placement, or automatic retry of a code-creation POST.
