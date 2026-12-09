# Sports Machine deployment recovery

## Why this path exists

The current Render service is a native Python service and its workspace has exhausted Render build-pipeline minutes. New native builds are failing. This repository now has a Docker image build that runs on GitHub Actions and publishes to GitHub Container Registry (GHCR), so Render can run a prebuilt image without compiling the source itself.

## One-time setup after the first container workflow succeeds

1. Open the repository's **Packages** section on GitHub.
2. Open the `sports-machine` container package and change package visibility to **Public**. The image must be public for an unauthenticated Render pull.
3. In Render, create a new Web Service using **Existing Image** (not a Git repository build).
4. Use `ghcr.io/tyson463/sports-machine:latest` initially. The image is built for `linux/amd64`, as Render requires. Once verified, prefer the immutable SHA tag shown in the GitHub Actions summary.
5. Choose the Singapore region and Free plan if available for this image service.
6. Copy the current service's environment variables into the new service. The current service has these keys (copy values from the existing service; never put secrets in GitHub):
   - `CREATOR_EMAILS`
   - `LOGIN_RATE_LIMIT_PEPPER`
   - `SPORTS_MACHINE_INGEST_TOKEN`
   - `SPORTS_MACHINE_TELEGRAM_DELIVERY_TOKEN`
   - `SPORTS_MARKET_DATABASE_URL`
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_WEBHOOK_SECRET`
7. Keep the existing PostgreSQL database and use the same `SPORTS_MARKET_DATABASE_URL`. Do not create an empty replacement database.
8. Set the health check path to `/health` if Render requests one.
9. Verify `/health`, `/sports/data/health`, and `/docs` on the new service. Confirm PostgreSQL storage and existing event/quote counts before switching any clients or webhook URLs.
10. Only after verification, update the GitHub Actions repository variable `SPORTS_MACHINE_API_URL` to the new service URL and update the Telegram webhook to the new URL. Keep the old service running until all checks pass.
11. In the new service's Settings page, create a Deploy Hook. Add its URL to the GitHub repository Actions secrets as `RENDER_DEPLOY_HOOK_URL`. The image workflow will then trigger a Render image deploy after each successful GHCR publication. Image-backed services do not auto-deploy from tag changes by themselves; the deploy hook supplies that trigger.

## First-time GitHub package setup

After the first successful **Build and publish Sports Machine container** workflow, open the repository's Packages section, open the `sports-machine` package, and change its visibility to **Public**. Render can then pull it without a registry credential. If you prefer a private package, create a GitHub personal access token with `read:packages` and add it as a Render GHCR registry credential instead.

## Rollback

If the new service fails, leave the old Render service and its database untouched and point `SPORTS_MACHINE_API_URL` and the Telegram webhook back to the old URL. Do not delete the old service or database during migration.

## Security

Never copy environment variable values into source control, issue comments, logs, or chat. Do not expose the Telegram bot token, ingest token, webhook secret, rate-limit pepper, or database URL. Booking-code and odds-provider credentials are used by GitHub Actions and are not part of the current Render service's environment-variable list.
