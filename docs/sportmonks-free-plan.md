# Sportmonks free-plan integration

Status: discovery adapter implemented; live account access not yet verified.

## Free-plan scope

Sportmonks currently documents its forever-free football plan as covering only:
- Danish Superliga (league ID 271)
- Scottish Premiership (league ID 501)

The provider states that the free plan requires no credit card and does not expire. This is suitable for an initial integration and coverage test, but it does not cover the major European competitions used by Sports Machine.

## Safe first connection

1. Create a free account at https://my.sportmonks.com/register.
2. Generate an API token in the Sportmonks dashboard.
3. Add it to the GitHub repository as an Actions secret named `SPORTMONKS_API_TOKEN`.
4. Run the manual workflow named **Sportmonks Free Plan Probe**.
5. Review the artifact for the leagues and seasons actually returned to the account.

Never paste the token into source code, an issue, a commit, or a chat message.

## Important data-use gate

The initial workflow is read-only. It checks account access and season metadata only; it does not download, store, publish, train on, or score against provider data.

Before enabling historical-result ingestion, Sports Machine must verify that the applicable free-plan terms permit the exact intended uses: automated retrieval, retention/storage, commercial display, derived analytics, and machine-learning/model training. A free API key or a successful response does not establish those rights.

## API details

- API: Sportmonks Football API v3
- Base URL: https://api.sportmonks.com/v3/football
- League lookup: `GET /leagues/{league_id}?include=seasons`
- Authentication: `api_token` query parameter, supplied only at runtime
- Official free-plan coverage and FAQ: https://www.sportmonks.com/faq/
- Official API v3 request guide: https://docs.sportmonks.com/v3/welcome/making-your-first-request

## Current limitations

- No API token is configured in the repository by this change.
- Live provider access has not yet been tested.
- Free coverage is limited to two leagues; it is not a free source for Premier League, La Liga, Serie A, Bundesliga, Ligue 1, or the other main competitions.
- The adapter intentionally creates no historical CSV files until access, data shape, and licence scope are verified.
