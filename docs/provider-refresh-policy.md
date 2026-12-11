# Sports Machine provider refresh policy

## Current safe schedule

- General quota-metered provider sync runs once daily at 06:17 UTC.
- The read-only Kenya BetPawa + SportyBet collector runs hourly, capped at five matched fixtures per run, to keep its two-bookmaker prices within the football selector 60-minute freshness gate.
- OddsPapi is capped at 6 requests per run: account check, market catalogue, two sport fixture lists, and at most one odds lookup for each selected sport.
- Football is selected every day. The second sport rotates daily.
- The Odds API is disabled by default through the `THE_ODDS_API_ENABLED` repository variable because its latest provider report showed zero requests remaining. Re-enable it only after its quota reset is verified.
- The continuous slip builder still checks every 30 minutes, but it does not call odds providers.
- The builder and provider-sync generator require quotes no older than 15 minutes. If no qualifying quotes exist, no slip is published.

## Why refreshes are not more frequent

The latest available OddsPapi account report showed a 250-request allowance, 192 requests reported at the sync check, and 57 remaining before that sync; that run used 11 requests. The period/reset interval was not exposed in the report. The current adapter now caps each daily run at six requests and reads the provider's live account usage before continuing. It skips when the remaining allowance cannot safely cover the planned request set.

The latest The Odds API report showed 0 requests remaining and marked the quota exhausted, so its integration is disabled by default. Set the repository variable `THE_ODDS_API_ENABLED=true` only after its allowance has reset and the provider account confirms remaining credits.

Do not increase cadence or request budgets until each account's quota reset interval and current remaining allowance are verified. API-Sports scheduled historical backfill remains disabled.

## What the freshness rule means

A once-daily feed refresh cannot guarantee quotes remain under 15 minutes old throughout the day. The strict gate is intentional: it prevents stale prices from being presented as current. Continuous generation means continuous eligibility checks, not a promise of continuous publications. More frequent publishing requires a verified larger data allowance or a separate authorised live feed.

## Evidence required before increasing spend

1. Record provider name, request limit, used count, remaining count, and reset interval.
2. Measure actual requests consumed by a complete successful sync.
3. Confirm the odds provider permits the intended use and redistribution.
4. Increase cadence only within a defined daily and monthly request budget.
5. Verify deployed PostgreSQL quote counts and latest quote timestamps before generating slips.


## Kenya two-bookmaker football path

The Kenya collector independently verifies matching 1X2 prices from BetPawa Kenya and SportyBet Kenya. The football selector may use this exact pair as a two-bookmaker consensus source; arbitrary two-bookmaker feeds retain the default three-bookmaker minimum. The estimate is labelled `two_bookmaker_kenya_consensus`, not an independently validated prediction. The hourly collection cap is five matched fixtures to control public-endpoint load. The downstream 60-minute quote-age gate remains unchanged; if collection fails or the quotes age out, the system publishes nothing.
