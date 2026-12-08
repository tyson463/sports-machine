# Sports Machine persistent storage runbook

## Current production storage

The primary deployment is `sports-machine-3` on Render. Its market/event observation store uses Neon PostgreSQL through the `SPORTS_MARKET_DATABASE_URL` environment variable. The application retains SQLite as the local-development and test fallback.

The PostgreSQL schema is created idempotently by the storage layer when the application first opens a connection. The production health endpoint reports `storage_backend=postgresql`; provider-sync verification now fails closed if the deployed API reports SQLite.

Do not add a Render persistent disk or scale SQLite replicas as a substitute for the shared database. The current Render service is on the Free plan and has one instance. Neon is the shared store across restarts and future API replicas.

## Deploy and secret handling

- Keep the Neon connection string only in Render environment variables.
- The production key is `SPORTS_MARKET_DATABASE_URL`; do not commit it to GitHub, documentation, workflow files, or issue comments.
- Preserve `SPORTS_MACHINE_INGEST_TOKEN` independently. It authenticates trusted ingestion requests and is not a database credential.
- Keep `SPORTS_MARKET_DB` for local SQLite development only; it does not override the configured PostgreSQL URL.
- The app's PostgreSQL connection uses the pooled Neon endpoint for ordinary API traffic. Use a direct endpoint only for migrations, dumps, or replication.

## Data rehydration

The previous SQLite file lived on Render's ephemeral filesystem. There is no reliable guarantee that its entire history survived a restart or that a single copy contains all observations. Do not claim that the old local file was fully migrated.

Repopulate the shared store from the trusted provider pipeline:
1. The provider-sync workflow obtains current provider data and sends bounded, idempotent batches to the deployed API.
2. The API writes event observations and odds quotes in one transaction.
3. The workflow checks `/sports/data/health`, requires `storage_backend=postgresql`, and checks that deployed counts are at least the counts inserted in that run.
4. Replaying the same provider batch is safe because exact observations are deduplicated.

Provider credentials and provider-side availability remain separate from database availability. A connected database does not mean a provider feed is healthy or that all competitions are mapped.

## Verification gate

Production storage is verified only when:
- Render's latest deploy is live;
- the API health response reports PostgreSQL, not SQLite;
- the provider-sync workflow succeeds through its deployed-storage verification step;
- the Neon tables contain the observations written by that workflow; and
- a subsequent restart/deploy retains the same records.

A successful build alone is not proof of database connectivity or complete provider ingestion. Until the full gate passes, do not describe the data feed as fully live or the model as validated.
