# BetPawa Kenya direct booking-code route

Sports Machine now has an opt-in direct adapter for the BetPawa Kenya storefront.

- Public catalogue lookup: `GET /api/sportsbook/v3/search?name=...`
- Event markets: `GET /api/sportsbook/v4/events/{event_id}`
- Code creation: `POST /api/sportsbook/v3/booking-number`
- Load-back: `GET /api/sportsbook/v3/booking-number/{code}`
- Kenya brand header: `x-pawa-brand: betpawa-kenya`

The Kenya storefront currently resolves at `ke.betpawa.com`; the old `.co.ke` hostname was retired. The adapter uses public prematch data only, makes exactly one booking POST, and accepts a code only if the returned slip contains exactly three loaded selections with the expected native market-type IDs. It never logs in, accesses a wallet, or places a wager.

## Safety and rollout

- The workflow performs a read-only API probe first.
- The direct route remains disabled if the probe fails.
- No paid API credits are used by this adapter.
- The endpoints are not a published stable developer API contract. A green unit-test run is not proof of live Kenya compatibility.
- Do not mark BetPawa as operational until a real Kenya fixture has been resolved and a generated code has been loaded back with all three exact selections.

Activation is controlled by the workflow output `BETPAWA_DIRECT_BOOKING_ENABLED`; no secret or API key is required by this public endpoint adapter.
