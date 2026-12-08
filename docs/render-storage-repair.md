# Render storage repair runbook

## Confirmed symptom

The provider ingestion API can accept an atomic batch containing events and quotes, but concurrent health probes return different SQLite quote counts. One response showed 200 event observations and 10,428 quotes, while other concurrent responses showed 200 events and only 4,000 or 4,200 quotes. This is consistent with requests being routed to multiple service instances that each have a separate local SQLite file.

A single successful health request is not sufficient proof of shared storage.

## Immediate lowest-cost topology

For the current SQLite implementation, run exactly one Render web-service instance and attach a persistent disk to that service:

1. In the Render dashboard, open the existing sports-machine-3 web service.
2. Set the instance count to **1**. Do not scale this SQLite-backed service horizontally.
3. Add a persistent disk, for example:
   - Name: sports-machine-data
   - Mount path: /var/data
   - Size: 1 GB to start; expand when actual usage requires it.
4. Set the service environment variable:
   - SPORTS_MARKET_DB=/var/data/sports_market_data.sqlite3
5. Redeploy/restart the service and verify the service is still using the expected start command.
6. Run the storage diagnostics workflow. All concurrent health probes must return the same event and quote counts, and the counts must include the full ingestion.

The existing render.yaml names a service opportunityos, not the live sports-machine-3 service. Do not apply that Blueprint blindly: it could create or modify the wrong service. Change the existing live service in the dashboard or inspect it through the connected Render integration first.

## Scaling beyond one instance

A Render persistent disk is attached to a single service instance; it is not a shared filesystem for horizontally scaled replicas. If the API needs multiple instances, migrate the market/event store to a managed PostgreSQL database and ensure every API instance uses the same DATABASE_URL. That requires a deliberate store-layer migration and data migration; do not simply point multiple SQLite instances at separate files.

## Verification gate

The storage diagnostics workflow sends 12 concurrent, cache-busted requests to /sports/data/health. Production readiness requires:
- every response to return the same event_observations and market_quotes counts;
- counts to be at least the number of records just ingested;
- a subsequent deployment restart to retain the same stored data.

Until those checks pass, slip generation must not treat the deployed database as a complete, reliable source.
