from pathlib import Path


def test_kenya_refresh_triggers_proposal_analysis_without_booking_attempt():
    workflow = Path(".github/workflows/continuous-slip-builder.yml").read_text()
    trigger = workflow.split("  workflow_run:", 1)[1].split("\npermissions:", 1)[0]
    assert "- Kenya Bookmaker Market Sync" in trigger

    booking = workflow.split(
        "      - name: Publish verified multi-sport booking codes", 1
    )[1].split("        run: python telegram_slip_publisher.py", 1)[0]
    core_refresh = (
        "github.event.workflow_run.name == "
        "'Sports Machine TheRundown Core-Sport Refresh'"
    )
    assert core_refresh in booking
    assert "Kenya Bookmaker Market Sync" not in booking

    cached_publish = workflow.split(
        "      - name: Publish cached verified codes", 1
    )[1].split("        run: python telegram_slip_publisher.py", 1)[0]
    assert "github.event_name != 'workflow_run'" in cached_publish
