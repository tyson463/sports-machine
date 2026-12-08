# Sports Machine data licensing and readiness

Last reviewed: 2026-12-08

## Data-source rules

Sports Machine is intended to become a commercial football intelligence product. Data must therefore come from providers whose licence explicitly permits the intended automated collection, storage, model development, and commercial display/use.

- **The Odds API** is the active odds/event integration. The adapter can discover sports, fetch mapped events and bookmaker prices, and normalize 1X2 quotes. Its scores endpoint can return live and recently completed scores for supported competitions, with completed games available up to three days back. It is not a substitute for a multi-season historical results licence.
- **API-Sports / API-Football** is currently returning an account-suspension response. The workflow now refuses to send API-Sports requests through GitHub's shared egress; reactivation and a dedicated egress route are separate provider/account requirements.
- **football-data.co.uk** is not used as an automated source for the commercial/AI product. Its published data page says the free dataset is intended for private individuals, not commercial data or training products using automated bots, scrapers, or AI. Existing historical files must not be assumed to carry commercial or model-training rights. See https://www.football-data.co.uk/data.php.

## Slip-generation pipeline

The repository has two distinct proposal paths:

1. slip_builder.py builds WIN slips from daily picks that have already passed the WIN MODE, day-risk, trap, and correlation gates.
2. The multi-market proposal pipeline requires explicit model probabilities from an exact, validated model version. market_model_registry.py is intentionally empty until a market model has passed a documented out-of-sample validation gate.

The daily-picks workflow now invokes the slip builder after picks are generated, but it requires a locally supplied fixtures/history dataset with suitable licence rights. It no longer downloads the private-use football-data.co.uk feeds automatically. Pick scoring and backtesting similarly require locally supplied licensed data.

## Remaining production gates

- Select and connect a historical results/fixtures provider whose licence permits commercial use and model development.
- Ingest recent scores/results and reconcile them against event IDs and source provenance.
- Verify persistent storage on the deployed API; a successful HTTP health response alone does not prove durable database storage.
- Confirm The Odds API quote ingestion end-to-end on the deployed API and monitor quota headers/remaining credits.
- Train and chronologically validate market-specific probabilities; do not use bookmaker-implied probabilities as an independent model edge.
- Generate slips only from fresh fixtures, fresh quotes, validated probabilities, and approved day-risk status.
- Keep all betting actions human-approved. Automated bet placement remains disabled.

## Honest status

Fixture/event ingestion has been exercised. Odds-provider synchronization now has explicit 1X2 mappings, but transfer to the deployed API most recently failed with a Cloudflare HTTP 520 origin-response error after an earlier 422 response. The push client now uses smaller batches, retries transient gateway errors, and reports safe server details. Until that transfer is verified, the deployed quote count must be treated as unconfirmed. The platform is not yet production-validated and no profit or betting outcome is guaranteed.
