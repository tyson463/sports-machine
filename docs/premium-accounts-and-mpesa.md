# Premium accounts and M-Pesa billing

## What is implemented

The account and billing foundation is in the Sports Machine API:

- `POST /auth/register` creates an account (email + 12-character minimum password) and returns a seven-day bearer session.
- `POST /auth/login` creates a new bearer session.
- `POST /auth/logout` revokes the current session.
- `GET /auth/me` returns the signed-in account and current entitlement.
- `GET /billing/plans` returns the configured monthly price and whether checkout is enabled.
- `POST /billing/mpesa/stk-push` starts a server-created KES payment for the signed-in account.
- `POST /billing/mpesa/callback` receives Safaricom's asynchronous STK callback.
- `GET /billing/payments/{payment_id}` exposes only the signed-in user's payment status.
- `GET /billing/pending-payment` returns the signed-in user's pending checkout so they can resume after a page reload.
- `POST /billing/payments/{payment_id}/verify` allows the signed-in owner to request one server-side Daraja reconciliation if the asynchronous callback is delayed or missed.
- A second STK Push is blocked while that account has an unresolved payment, preventing accidental duplicate prompts.
- `GET /premium/me` returns the server-side Premium entitlement.
- `/premium/slips/*` endpoints return the full feed/history only to accounts with an active subscription.

The public desk and public saved-snapshot endpoint are now limited to a one-slip / three-candidate preview. Full saved snapshots are retained server-side and require Premium authentication.

## Sign-in abuse protection

Sign-in failures are rate-limited in the shared database: five failures per normalized email or twenty failures per source IP within fifteen minutes trigger a temporary 429 response with a 15-minute retry window. Only keyed HMAC digests of email/IP identifiers are stored in the attempt table; raw source IPs are not persisted. Successful sign-in clears the email's failure history. Configure `LOGIN_RATE_LIMIT_PEPPER` as a long random Render secret so the pseudonymous identifiers are not derived from a public fallback value.

## Renewal behavior

Customers can request a manual renewal during the final seven days of the latest paid subscription. A renewal paid early is queued to begin at the end of the already-paid period, preserving unused days rather than overlapping or replacing them. Renewals are never charged automatically. If a subscription has more than seven days remaining, checkout stays blocked; after expiry, a new paid period begins immediately after verified payment.

## Payment safety

The browser cannot activate Premium. The backend creates the payment amount and associates it with the authenticated user before contacting Daraja. The callback is treated as a notification, not proof of payment. Before activation, the server:

1. Matches the callback CheckoutRequestID to a pending payment record.
2. Checks the callback amount against the server-stored amount.
3. Calls Daraja's STK Push status-query endpoint from the server.
4. Requires successful response/result codes and matching checkout + merchant request identifiers.
5. Creates one 30-day subscription tied uniquely to the payment record.

Duplicate callbacks do not create duplicate subscriptions. Failed, mismatched or unverifiable callbacks do not grant access. If Daraja status verification is temporarily unavailable, the payment stays in `pending_verification`.

Passwords are stored as salted scrypt hashes. Bearer tokens are random opaque values; only SHA-256 token hashes are stored. Sessions expire after seven days. Raw card data and M-Pesa PINs are never collected or stored.

## Render configuration required before live checkout

Set these as **Render environment variables** on the Sports Machine web service. Never put secret values in GitHub source files or ChatGPT messages.

| Variable | Value / purpose |
|---|---|
| `DARAJA_ENV` | `sandbox` initially; change to `production` only after Safaricom production approval |
| `DARAJA_CONSUMER_KEY` | Consumer key from the Daraja sandbox app |
| `DARAJA_CONSUMER_SECRET` | Consumer secret from the Daraja sandbox app |
| `DARAJA_SHORTCODE` | Sandbox shortcode supplied by Daraja (commonly `174379`) |
| `DARAJA_PASSKEY` | STK Push passkey supplied for that shortcode |
| `DARAJA_CALLBACK_URL` | `https://sports-machine-3.onrender.com/billing/mpesa/callback` |
| `PREMIUM_MONTHLY_PRICE_KES` | Monthly price in whole KES, selected by the product owner |

Checkout remains disabled until all Daraja credentials, an HTTPS callback URL, and a valid monthly price are configured. The repository does not contain real payment credentials. The first end-to-end test must use the Daraja sandbox and a Safaricom test number before any production activation.

## Current limitations / launch gates

- The account portal is served at `/account`; the public market preview remains at `/dashboard`.
- Daraja is not live-configured or end-to-end tested on the deployed service yet. Sandbox credentials and an approved callback configuration are still required.
- The 30-day Premium plan is currently a single fixed plan. Refunds, manual support review, invoice/tax handling, cancellation flows and international card payments are not yet implemented.
- Email verification and password reset are not yet implemented; do not advertise account recovery as available.
- Provider commercial-use permissions must be confirmed in writing before public paid launch. Premium must sell Sports Machine's analysis/workflow, not a standalone resale of provider odds data.
- The public endpoints expose a limited preview only; the Premium endpoints enforce an active server-side subscription on every request.


## Premium Telegram delivery

The Telegram integration is opt-in and subscription-gated:

- A signed-in customer with an active Premium entitlement requests a short-lived one-time link from `POST /premium/telegram/link`.
- The customer opens the returned Telegram bot link and presses Start. The bot webhook stores that chat ID only after validating the one-time token.
- `GET /premium/telegram/status` reports whether the customer's chat is linked.
- `DELETE /premium/telegram/link` unlinks the chat. Sending `/stop` to the bot also opts out and removes the stored chat ID.
- The webhook is `POST /integrations/telegram/webhook`; it requires Telegram's `X-Telegram-Bot-Api-Secret-Token` header.
- Internal delivery is `POST /internal/telegram/deliver`, protected by a separate bearer token. It accepts a stable `delivery_key` and a text `message` (maximum 3,900 characters).
- Each delivery rechecks active subscription dates, requires explicit opt-in, records per-customer status, suppresses duplicate successful/in-flight sends, and permits retries after a recorded failure. A network timeout after Telegram accepted a message can still create an ambiguous delivery; no external messaging API can guarantee exactly-once delivery.

Add these **Render environment variables** before enabling the bot:

| Variable | Purpose |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Bot token from BotFather; secret, never commit it |
| `TELEGRAM_BOT_USERNAME` | Public bot username without the @ |
| `TELEGRAM_WEBHOOK_SECRET` | Random high-entropy secret configured on Telegram's webhook |
| `SPORTS_MACHINE_TELEGRAM_DELIVERY_TOKEN` | Separate random secret for trusted delivery jobs; use the same value as the GitHub repository Actions secret of the identical name |

The `.github/workflows/premium-telegram-publish.yml` workflow runs daily at 07:00 UTC (10:00 EAT) and can also be run manually. It calls the protected `/internal/telegram/publish-latest` endpoint, which generates a full server-side proposal snapshot, formats Sports Machine's own summary, and delivers it once per UTC day to active, opted-in subscribers. If there are no qualifying proposals, no message is sent. Add `SPORTS_MACHINE_TELEGRAM_DELIVERY_TOKEN` both to Render's environment and to GitHub repository Settings → Secrets and variables → Actions. The workflow skips cleanly until the GitHub secret is configured.

Set the Telegram webhook URL to `https://sports-machine-3.onrender.com/integrations/telegram/webhook` with the same webhook secret. Do not enable customer messaging until all four variables and the webhook are configured. No Telegram credentials are stored in the repository. A delivery job must send only Sports Machine's own analysis/summary and must use a unique stable delivery key for each publication; do not forward raw provider feeds.

The integration code and database tables are deployed with the app, but customer delivery is **not live-verified** until the bot is configured, a test account links successfully, an active test subscription is present, and a real Telegram delivery is confirmed.

## Safe sandbox acceptance checklist

1. Create a Daraja sandbox app and set the Render variables above.
2. Set a temporary test monthly price in Render (e.g. KES 1 only for sandbox acceptance).
3. Register a test Sports Machine account at `/account`.
4. Request an STK Push to a Safaricom sandbox test number.
5. Confirm that a pending STK request does not grant Premium.
6. Complete the sandbox payment and verify the callback + server-side status query.
7. Confirm exactly one 30-day entitlement is created and the full Premium API works.
8. Replay the same callback and confirm no duplicate subscription.
9. Test cancellation, wrong amount, unknown checkout ID and status-query outage; none may grant Premium.
10. Remove the temporary test price and credentials before preparing production credentials.
