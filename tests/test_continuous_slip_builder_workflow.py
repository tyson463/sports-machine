from pathlib import Path


WORKFLOW = Path(".github/workflows/continuous-slip-builder.yml").read_text(encoding="utf-8")


def test_multi_sport_generation_runs_once_before_local_preview_is_created():
    assert 'preview=false&run=${GITHUB_RUN_ID}' in WORKFLOW
    assert 'preview=true&run=${GITHUB_RUN_ID}' not in WORKFLOW
    assert "Create compact preview from the single full production generation" in WORKFLOW
    assert WORKFLOW.count("/slips/automatic?") == 1


def test_publisher_uses_full_feed_to_top_up_the_persistent_queue():
    assert WORKFLOW.count("SLIPS_JSON: automatic_multi_sport_internal.json") == 2
    assert WORKFLOW.count('DAILY_SLIP_QUEUE_ENABLED: "true"') == 2
    assert WORKFLOW.count("DAILY_SLIP_QUEUE_JSON: daily_slip_queue.json") == 2
    assert 'DAILY_SLIP_QUEUE_ENABLED: "false"' not in WORKFLOW


def test_football_diagnostics_do_not_consume_the_multi_sport_daily_cap():
    assert "/slips/football/automatic?" in WORKFLOW
    assert "sports=football&markets=1x2&preview=false" not in WORKFLOW


def test_full_generation_and_actual_delivery_report_are_archived():
    assert "automatic_multi_sport_internal.json" in WORKFLOW
    assert "multisport_booking_delivery.json" in WORKFLOW
    assert 'report_path = Path("multisport_booking_delivery.json")' in WORKFLOW


def test_full_multi_sport_generation_runs_after_fresh_kenya_ingestion():
    ingestion_step = WORKFLOW.index("Ingest Kenya bookmaker batch into local market store")
    generation_step = WORKFLOW.index("Generate full authenticated multi-sport slips from production prediction engine")
    football_diagnostic_step = WORKFLOW.index("Generate football proposals from the production prediction engine")
    publisher_step = WORKFLOW.index("Publish verified multi-sport booking codes")
    assert ingestion_step < generation_step < football_diagnostic_step < publisher_step
    assert "Merge validated football proposals into unified publishing feed" not in WORKFLOW
    assert "Verify single unified multi-sport feed and daily generation cap" in WORKFLOW
    assert 'REQUIRE_VALIDATED_MODEL_FOR_BOOKING: "true"' in WORKFLOW


def test_daily_queue_persists_independently_of_telegram_credentials():
    queue_step = WORKFLOW.index("Persist fresh proposals to daily queue independently of Telegram")
    publisher_step = WORKFLOW.index("Publish verified multi-sport booking codes")
    persist_step = WORKFLOW.index("Persist publication ledger")
    queue_block = WORKFLOW[queue_step:publisher_step]
    persist_block = WORKFLOW[persist_step:]
    assert queue_step < publisher_step < persist_step
    assert "if: always()" in queue_block
    assert "prepare_daily_queue" in queue_block
    assert 'QUEUE_MAX_QUOTE_AGE_MINUTES: "15"' in queue_block
    assert "if: always()" in persist_block
    assert "steps.credentials.outputs.configured == 'true'" not in persist_block
