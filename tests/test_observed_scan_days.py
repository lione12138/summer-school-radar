import json
from datetime import date

import pytest

from research_school_radar.audit_report import build_audit_report, render_markdown
from research_school_radar.run_date import evaluation_date
from research_school_radar.scan_health import build_source_health, status_refresh_manifest
from research_school_radar.scan_quality import attach_extraction_health, persistent_source_failures
from research_school_radar.source_day_streaks import day_streak_totals


def scan(day, previous=None, **outcomes):
    rows = build_source_health(
        attempted_names=list(outcomes),
        succeeded_names={name for name, result in outcomes.items() if result != "failed"},
        stale_names={name for name, result in outcomes.items() if result == "stale"},
        previous=previous, generated=day,
    )
    quality = {"per_source": {
        name: {"extracted_records": int(result in ("record", "stale"))} for name, result in outcomes.items()
    }}
    attach_extraction_health(rows, quality, previous)
    quality["observed_day_streaks"] = day_streak_totals(rows)
    return {"mode": "full", "generated": day, "healthy": True, "source_health": rows, "quality": quality}


def test_retry_replaces_today_and_preserves_the_prior_scan_day():
    first = scan("2026-12-23", down="failed", blank="empty")
    second = scan("2026-12-25", first, down="failed", blank="empty")
    retry = scan("2026-12-25", second, down="stale", blank="empty")
    down, blank = retry["source_health"]
    assert down["consecutive_failures"] == blank["consecutive_empty_scans"] == 3
    assert down["observed_days"] == {
        "scanned": 2, "failed": 2, "stale_if_error": 1, "no_fallback": 0, "empty": 0,
    }
    assert blank["observed_days"]["empty"] == 2
    corrected = scan("2026-12-25", retry, down="empty", blank="record")
    down, blank = corrected["source_health"]
    assert down["observed_days"]["failed"] == down["observed_days"]["stale_if_error"] == 0
    assert down["observed_days"]["empty"] == 1
    assert blank["observed_days"]["empty"] == 0
    again = scan("2026-12-25", corrected, down="failed", blank="empty")
    assert again["quality"] == second["quality"]
    next_scan = scan("2026-12-28", corrected, down="failed", blank="empty")
    down, blank = next_scan["source_health"]
    assert down["observed_days"]["no_fallback"] == blank["observed_days"]["empty"] == 1
    assert down["observed_days"]["scanned"] == blank["observed_days"]["scanned"] == 3


@pytest.mark.parametrize("old_date,days", [
    ("2026-12-23", 2), ("2026-12-25", 1), (None, 1), ("invalid", 1), ("2026-12-28", 1),
])
def test_legacy_run_counts_never_backfill_unknown_scan_dates(old_date, days):
    previous = {"mode": "full", "generated": old_date, "source_health": [
        {"name": "down", "status": "failed", "consecutive_failures": 43, "last_success": "2026-10-01"},
        {"name": "blank", "status": "healthy", "consecutive_empty_scans": 43, "extracted_records": 0},
        {"name": "unknown", "status": "healthy", "consecutive_empty_scans": 43},
    ]}
    latest = scan("2026-12-25", previous, down="failed", blank="empty", unknown="empty")
    down, blank, unknown = latest["source_health"]
    assert down["consecutive_failures"] == blank["consecutive_empty_scans"] == 44
    assert persistent_source_failures(latest["source_health"]) == ["down"]
    assert down["observed_days"]["no_fallback"] == blank["observed_days"]["empty"] == days
    assert unknown["observed_days"]["empty"] == 1
    assert "3" not in latest["quality"]["observed_day_streaks"]


def test_status_refresh_neither_increments_nor_erases_observed_days(tmp_path):
    first = scan("2026-12-21", lost="failed", cached="stale", none="empty", worked="record")
    second = scan("2026-12-23", first, lost="failed", cached="stale", none="empty", worked="record")
    with evaluation_date(date(2026, 12, 24)):
        refreshed = status_refresh_manifest(status_refresh_manifest(second))
    assert refreshed["source_scan"] == second
    latest = scan("2026-12-25", refreshed, lost="failed", cached="stale", none="empty", worked="empty")
    assert latest["quality"]["observed_day_streaks"]["3"] == {
        "scanned": 4, "failed": 2, "stale_if_error": 1, "no_fallback": 1, "empty": 1,
    }
    secret = "timeout at https://test.invalid/private-token"
    second["source_health"][0]["error"] = secret
    second["source_health"][0]["observed_days"][secret] = 9
    (tmp_path / "scan-manifest.json").write_text(json.dumps(refreshed), encoding="utf-8")
    report = build_audit_report(tmp_path)
    assert report["source_scan"]["generated"] == "2026-12-23"
    assert report["source_scan"]["observed_day_streaks"] == second["quality"]["observed_day_streaks"]
    assert "| 2+ | 4 | 2 | 1 | 1 | 1 |" in render_markdown(report)
    assert secret not in json.dumps(report) and secret not in render_markdown(report)


def test_legacy_audit_needs_a_known_scan_date():
    rows = [{"name": "a", "status": "failed", "consecutive_failures": 30, "coverage_stage": "stale_if_error"},
            {"name": "b", "status": "healthy", "consecutive_empty_scans": 5, "extraction_health": "no_records"}]
    assert not day_streak_totals(rows)
    assert day_streak_totals(rows, "2026-12-25") == {
        "1": {"scanned": 2, "failed": 1, "stale_if_error": 1, "no_fallback": 0, "empty": 1}
    }
