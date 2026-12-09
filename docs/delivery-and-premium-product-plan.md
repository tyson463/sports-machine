# Sports Machine delivery and premium product plan

## Product direction

Sports Machine is a multi-sport intelligence product. Slip proposals are one paid feature, not a promise of winning bets. Every proposal remains review-only; the platform never places bets.

## Delivery centre

1. **Web desk (source of truth):** authenticated user accounts, a dated slip feed, full slip details, market/source freshness, status history, filters by sport/competition/market, and saved favourites.
2. **Telegram delivery (first outbound channel):** a bot posts newly generated proposals to a configured private channel or group. The web desk remains the canonical history so users do not lose slips when Telegram delivery fails.
3. **Delivery controls:** deduplicate by generated slip ID, record sent/failed status, retry safely, and allow per-user sport/market preferences. Never send a duplicate because a scheduled workflow was replayed.

The provider workflow now supports an optional single Telegram destination. It is disabled until GitHub Actions secrets `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` are configured. This is an operations channel, not yet per-customer delivery.

## Market expansion

### Provider request status
- The evaluator can process winner, matched over/under totals and binary yes/no markets when complete quotes exist.
- The Odds API adapter has mappings for totals across several sports and BTTS for football, but the first expanded provider request returned HTTP errors for all 32 competition mappings.
- To protect the live feed, the scheduled provider configuration has been rolled back to the previously working h2h/winner-only requests while HTTP status diagnostics are added. Totals and BTTS remain supported by the evaluator but are not claimed as live-connected until a successful provider sync confirms them.
- Spreads/handicaps, team totals, player props, corners and cards remain future adapters; each needs exact line/outcome matching and provider availability checks.

### Next market adapters
- Point spreads / handicaps with signed-line normalization and matched opposite sides.
- Team totals and alternate totals with exact line pairing.
- Football double chance, draw-no-bet, corners and cards only after provider market availability and selection semantics are confirmed.
- Tennis set markets and player props only when a licensed feed supplies complete outcomes and line metadata.
- Player/team props and period/quarter markets must be treated as separate market families, with market-specific settlement rules.

Do not request every catalogue market blindly. Provider market availability and quota costs differ by sport and competition. Track requested, returned, rejected and stale market counts. Never fabricate missing markets or relax freshness/bookmaker gates just to produce more slips.

## Premium product model

### Free
- A limited delayed/preview feed.
- Basic sport and competition coverage.
- Small daily view allowance and public educational explanations.

### Premium
- Full live/most-recent proposal feed.
- More sports and market filters.
- Telegram alerts and personal delivery preferences.
- Full proposal history, odds movement snapshots, bookmaker breadth and market freshness.
- Research notes, risk flags and exportable reports.

### Pro / analyst (later)
- Custom watchlists, advanced market movement, deeper historical comparisons, API access and team/workspace seats.

Premium access must be server-enforced. Hiding premium cards in the browser is not security.

## Billing and access architecture

1. Add accounts and verified sessions.
2. Add subscription records with plan, status, start/end, provider transaction reference and audit timestamps.
3. Verify payment callbacks server-to-server before granting access; make callback handling idempotent.
4. For Kenya, evaluate M-Pesa Daraja STK Push first; add card/mobile-money options for international customers after the first paid cohort validates demand.
5. Enforce entitlement checks on every premium API route and Telegram delivery job.
6. Add cancellation, expiry, failed-payment, refund and support paths before public launch.

Never store raw card data or payment PINs. Never activate a subscription from a client-side success redirect alone.

## Reliability and commercial validation

- Persist each generated slip before attempting delivery.
- Store immutable generation snapshot, quote timestamps, bookmaker count, market and selection, combined odds and the caveat that consensus is not a validated probability model.
- Measure provider coverage, market availability, successful deliveries, active users, trial-to-paid conversion, churn, refunds and support burden.
- Publish historical performance transparently, including voids, losses, odds movement and sample size. Do not market a guaranteed win rate or imply that consensus probabilities are independently validated.

## Rollout gates

- **Gate 1:** market expansion tests pass; no same-fixture correlated legs inside a slip.
- **Gate 2:** Telegram delivery is tested in a private channel with duplicate/retry protection.
- **Gate 3:** persistent web history and user accounts are live.
- **Gate 4:** payment verification and server-side premium entitlements are tested end-to-end.
- **Gate 5:** public launch only after privacy, terms, responsible-use, billing and operational support are ready.
