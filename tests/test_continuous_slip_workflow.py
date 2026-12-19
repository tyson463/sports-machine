from pathlib import Path


def test_core_refresh_runs_kenya_sync_before_single_downstream_builder():
    kenya = Path(".github/workflows/kenya-bookmaker-market-sync.yml").read_text()
    kenya_trigger = kenya.split("  workflow_run:", 1)[1].split("\npermissions:", 1)[0]
    assert "- Sports Machine TheRundown Core-Sport Refresh" in kenya_trigger
    assert "github.event.workflow_run.conclusion == 'success'" in kenya

    builder = Path(".github/workflows/continuous-slip-builder.yml").read_text()
    builder_trigger = builder.split("  workflow_run:", 1)[1].split("\npermissions:", 1)[0]
    assert "- Kenya Bookmaker Market Sync" in builder_trigger
    assert "Sports Machine TheRundown Core-Sport Refresh" not in builder_trigger
    rundown_step = builder.split(
        "      - name: Refresh one TheRundown sport snapshot", 1
    )[1].split("\n      - name:", 1)[0]
    assert "github.event_name == 'schedule'" in rundown_step
    assert "github.event_name == 'workflow_dispatch'" in rundown_step
    assert "github.event_name == 'workflow_run'" not in rundown_step

    booking = builder.split(
        "      - name: Publish verified multi-sport booking codes", 1
    )[1].split("        run: python telegram_slip_publisher.py", 1)[0]
    assert "github.event.workflow_run.event == 'workflow_run'" in booking
    assert "github.event.workflow_run.event == 'schedule'" not in booking

    cached_publish = builder.split(
        "      - name: Publish cached verified codes", 1
    )[1].split("        run: python telegram_slip_publisher.py", 1)[0]
    assert "github.event_name != 'workflow_run'" in cached_publish


def test_continuous_builder_captures_event_intelligence_without_blocking_slips():
    workflow = Path(".github/workflows/continuous-slip-builder.yml").read_text()
    step = workflow.split(
        "      - name: Capture event-level market intelligence", 1
    )[1].split("\n      - name:", 1)[0]
    assert "continue-on-error: true" in step
    assert "/sports/intelligence/events?" in step
    assert '"max_quote_age_minutes": 15' in step
    assert "sports_event_intelligence.json" in workflow
    assert workflow.index("Capture event-level market intelligence") > workflow.index(
        "Capture production quote-provider diagnostics for generated fixtures"
    )


def test_builder_runs_only_after_core_then_kenya_refresh():
    kenya = Path(".github/workflows/kenya-bookmaker-market-sync.yml").read_text()
    assert 'cron: "7,37 * * * *"' in kenya
    assert "- Sports Machine TheRundown Core-Sport Refresh" in kenya

    builder = Path(".github/workflows/continuous-slip-builder.yml").read_text()
    trigger = builder.split("  workflow_run:", 1)[1].split("\npermissions:", 1)[0]
    assert "- Kenya Bookmaker Market Sync" in trigger
    assert "  push:" not in builder.split("\npermissions:", 1)[0]
    job = builder.split("  build-and-publish:", 1)[1].split("\n    runs-on:", 1)[0]
    assert "github.event.workflow_run.conclusion == 'success'" in job
    assert "github.event.workflow_run.event == 'workflow_run'" not in job


def test_event_intelligence_capture_pages_all_available_events():
    workflow = Path(".github/workflows/continuous-slip-builder.yml").read_text()
    step = workflow.split(
        "      - name: Capture event-level market intelligence", 1
    )[1].split("\n      - name:", 1)[0]
    assert "page_size = 100" in step
    assert '"offset": offset' in step
    assert "while pages < 20" in step
    assert '"pagination"' in step
    assert '"complete": len(all_events) >= total_events' in step


def test_event_intelligence_report_includes_price_edge_quality_metrics():
    workflow = Path(".github/workflows/continuous-slip-builder.yml").read_text()
    step = workflow.split(
        "      - name: Capture event-level market intelligence", 1
    )[1].split("\n      - name:", 1)[0]
    assert "market_reference_edge_percent" in step
    assert "edge >= 2.0" in step
    assert "best_price_is_from_complete_market" in step
    assert "single_book_references" in step
    assert "bookmaker-derived, not independent predictions" in step
