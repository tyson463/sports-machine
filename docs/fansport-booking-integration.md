# FanSport booking-code integration

Sports Machine uses the Manage Bet Codes API to search FanSport fixtures, resolve the three requested selections, and mint a FanSport share code. It does not log in to a FanSport player account, access a wallet, place a wager, or handle funds.

## Required credential

1. Create a Manage Bet Codes account and verify its email.
2. Open the API dashboard and create an API key with booking access.
3. In the GitHub repository, open **Settings → Secrets and variables → Actions → New repository secret**.
4. Create the secret named `FANSPORT_MBC_API_KEY` and paste the API key as its value. Never put the key in source code, Telegram, or a chat message.
5. Keep the existing `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` secrets configured.

The continuous slip builder sets `REQUIRE_FANSPORT_BOOKING_CODE=true`. It will not publish a customer slip unless FanSport returns a code whose load-back verification succeeds. If the credential is missing, a fixture is ambiguous, a market is unavailable, or odds have changed, the slip is skipped and the run report explains why.

## Booking flow

1. Search FanSport for all three exact fixtures.
2. Require exact home/away fixture matches and an available matching market/outcome.
3. Resolve all three picks in strict mode.
4. Book the resolved plan with `accept_odds_change=false`.
5. Require `success=true`, `verified=true`, and a returned booking code.
6. Include the FanSport code and FanSport's current combined odds in the Telegram post.

Plans expire after ten minutes. Each successful code booking consumes API action credits; pick resolution uses the provider's daily search/resolve work-unit allowance. Monitor API usage before increasing publishing volume.

## Important limitations

- FanSport's presence in the third-party bookmaker catalog confirms Manage Bet Codes advertises code booking support; it does not guarantee every sport, fixture, market, or selection is available at every moment.
- The source multi-bookmaker odds are not the FanSport code odds. Telegram shows FanSport's returned combined odds separately.
- The code is a shareable betslip reference only. Customers must independently open FanSport, review the selections and current terms, and decide what to do.
- A code is not a bet receipt and does not mean a wager has been placed.
- Use only where the customer is legally eligible and of legal age.

## References

- Manage Bet Codes authentication: https://managebetcodes.app/docs/authentication
- FanSport bookmaker capabilities: https://managebetcodes.app/docs/bookmakers
- Event search: https://managebetcodes.app/docs/search
- Resolve picks: https://managebetcodes.app/docs/resolve
- Book a slip: https://managebetcodes.app/docs/book
