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
- Fix deployed storage topology before production use. A concurrent 12-request diagnostic observed two different quote counts (4,000 and 4,200) while event counts were 200, proving requests can reach isolated SQLite stores. Configure a single Render instance with a persistent disk, or migrate all API workers to one shared PostgreSQL database; do not run multi-instance SQLite.
- Confirm The Odds API quote ingestion end-to-end on the deployed API and monitor quota headers/remaining credits.
- Train and chronologically validate market-specific probabilities; do not use bookmaker-implied probabilities as an independent model edge.
- Generate slips only from fresh fixtures, fresh quotes, validated probabilities, and approved day-risk status.
- Keep all betting actions human-approved. Automated bet placement remains disabled.

## Honest status

Fixture/event ingestion has been exercised. Odds-provider synchronization now has explicit 1X2 mappings, but transfer to the deployed API now successfully inserts events and odds quotes through atomic event-plus-quote batches. However, a 12-request concurrent storage diagnostic found inconsistent quote counts across requests (4,000 versus 4,200), indicating isolated per-instance SQLite stores. The deployed data layer is not production-safe until the service uses one persistent shared database. Until that transfer is verified, the deployed quote count must be treated as unconfirmed. The platform is not yet production-validated and no profit or betting outcome is guaranteed.


## Kenya regulatory review gate

Before a paid launch that generates or distributes bookmaker booking codes, facilitates bookmaker selection, or otherwise integrates with gambling operators, obtain a written Kenyan legal assessment and, where appropriate, confirmation from the Gambling Regulatory Authority of Kenya. Do not assume that describing Sports Machine as an analytics product automatically removes it from gambling-software or platform rules.

The Gambling Control Act, 2025 includes licensing provisions for bookmaking, online gambling, and gambling software/platform services. The 2026 Licensing Regulations include a licence category for gambling software or platforms. The exact classification of this product and its proposed features requires qualified Kenyan legal review; this document is not a legal determination.

References:
- Gambling Control Act, 2025: https://kenyalaw.org/akn/ke/act/2025/14/eng@2025-08-12
- Gambling Control (Licensing) Regulations, 2026: https://kenyalaw.org/akn/ke/act/ln/2026/111/eng@2026-06-29
- Gambling Control (Conduct of Gambling Operations) Regulations, 2026: https://kenyalaw.org/akn/ke/act/ln/2026/112/eng@2026-06-29
