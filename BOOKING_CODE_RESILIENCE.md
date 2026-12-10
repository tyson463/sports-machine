# Booking-code resilience

Sports Machine's football booking-code stream is independent of the research-price freshness gate.

## Required and optional GitHub Actions secrets

- `FANSPORT_MBC_API_KEY`: primary Manage Bet Codes API key.
- `MYBETCODE_API_KEY`: primary MyBetCode API key.
- `FANSPORT_MBC_API_KEYS`: optional comma- or newline-separated backup keys from separately authorized Manage Bet Codes accounts.
- `MYBETCODE_API_KEYS`: optional comma- or newline-separated backup MyBetCode keys.

The primary key is tried first. A key that reports insufficient credits, authentication failure, or rate limiting is skipped for the remainder of the run. The workflow can rotate to another configured key.

## Credit and quota behavior

- Manage Bet Codes reports credits at the API-account level. Its available bookmaker targets share that account's credit pool; adding another bookmaker target does not replenish API credits.
- A verified Manage Bet Codes booking requires two usable credits. If the account has fewer than two, the key is cooled down for 24 hours.
- MyBetCode HTTP 429/rate-limit responses also trigger a 24-hour cooldown.
- Cooldowns store only a short SHA-256 key fingerprint and expiry timestamp, never the API key itself. GitHub Actions cache carries cooldowns across scheduled runs and UTC date boundaries.
- After replenishing credits or adding backup keys, manually run **Sports Machine Continuous Slip Builder** with `reset_booking_provider_cooldowns=true) to clear the cached cooldown state immediately.
- Add another authorized API key with available credits or replenish the account to restore code creation when all configured keys are cooling down.

## Verification and publishing rules

- Research odds are used only to discover fixture/selection candidates; the booking-code stream does not reject a candidate solely because its research quote timestamp is stale.
- The configured bookmaker must independently return the exact fixture and current market/outcome.
- All three selections must resolve strictly. Automatic odds changes are disabled.
- A code is published only after the bookmaker/provider reports successful load-back verification.
- At most one verified code is published per workflow run; the autonomous schedule runs every 15 minutes. The full candidate pool is searched so a failed fixture mapping can fall through to another candidate.
- No wager is placed by this workflow.
