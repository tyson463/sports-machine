# Sports Machine provider refresh policy

## Current safe schedule

- Provider sync runs once daily at 06:17 UTC.
- OddsPapi is capped at 6 requests per run: account check, market catalogue, two sport fixture lists, and at most one odds lookup for each selected sport.
- Football is selected every day. The second sport rotates daily.
- The continuous slip builder still checks every 30 minutes, but it does not call odds providers.
- The builder and provider-sync generator require quotes no older than 15 minutes. If no qualifying quotes exist, no slip is published.

## Why refreshes are not more frequent

The latest available OddsPapi account report showed a 250-request allowance and 190 requests used before its sync; the sync report then recorded 11 requests. The period/reset interval was not exposed in that report. The current adapter now uses a six-request cap and reads the provider's live account usage before continuing. It skips when the remaining allowance cannot safely cover the planned request set.

Do not increase cadence or request budgets until the account's quota reset interval and current remaining allowance are verified. The Odds API has a separate provider quota; its existing daily sync remains unchanged. API-Sports scheduled historical backfill remains disabled.

## What the freshness rule means

A once-daily feed refresh cannot guarantee quotes remain under 15 minutes old throughout the day. The strict gate is intentional: it prevents stale prices from being presented as current. Continuous generation means continuous eligibility checks, not a promise of continuous publications. More frequent publishing requires a verified larger data allowance or a separate authorised live feed.

## Evidence required before increasing spend

1. Record provider name, request limit, used count, remaining count, and reset interval.
2. Measure actual requests consumed by a complete successful sync.
3. Confirm the odds provider permits the intended use and redistribution.
4. Increase cadence only within a defined daily and monthly request budget.
5. Verify deployed PostgreSQL quote counts and latest quote timestamps before generating slips.
