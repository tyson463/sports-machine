def test_daily_pipeline_and_reporting_modules_import():
    import picks_run
    import prediction_autopsy_run
    import verify_evidence_vault

    assert callable(picks_run.main)
    assert callable(prediction_autopsy_run.main)
    assert callable(verify_evidence_vault.main)
