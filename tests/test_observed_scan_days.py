import json
from datetime import date

import pytest

from research_school_radar.audit_report import build_audit_report, render_markdown
from research_school_radar.run_date import evaluation_date
from research_school_radar.scan_health import build_source_health, status_refresh_manifest
from research_school_radar.scan_quality import PERSISTENT_FAILURE_THRESHOLD, attach_extraction_health, persistent_source_failures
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


def test_failure_actions_use_latest_reason_and_existing_run_threshold(tmp_path):
    threshold = PERSISTENT_FAILURE_THRESHOLD
    old = {"status": "failed", "consecutive_failures": threshold, "last_success": "2026-11-20"}
    rows = [
        dict(old, name="Late", coverage_stage="http_403", consecutive_failures=threshold + 7),
        dict(old, name="Early", coverage_stage="access_challenge",
             observed_days={"scanned": 3, "failed": 2, "stale_if_error": 0, "no_fallback": 1, "empty": 0}),
        dict(old, name="Old", coverage_stage="http_503", stale_if_error=True),
        dict(old, name="TLS", coverage_stage="tls_error"),
        dict(old, name="Name", coverage_stage="dns_error"),
        dict(old, name="Wait", coverage_stage="timeout"),
        dict(old, name="Method", coverage_stage="http_405"),
        dict(old, name="Recent", coverage_stage="http_403", consecutive_failures=threshold - 1),
        dict(old, name="Recovered", status="healthy"),
    ]
    latest = {"mode": "full", "generated": "2026-12-25", "source_health": rows}
    (tmp_path / "scan-manifest.json").write_text(json.dumps(status_refresh_manifest(latest)), encoding="utf-8")
    report = build_audit_report(tmp_path)
    failures = report["source_scan"]["persistent_failures"]
    assert failures["minimum_runs"] == threshold
    groups = failures["groups"]
    assert {key: [r["name"] for r in group["sources"]] for key, group in groups.items()} == {
        "access": ["Early", "Late"], "network": ["Name", "Wait"], "tls": ["TLS"], "other": ["Method"], "stale": ["Old"],
    }
    assert groups["stale"]["sources"][0]["stage"] == "stale_if_error"
    markdown = render_markdown(report)
    assert "### Access (2)" in markdown and "### TLS (1)" in markdown
    assert f"| Early | access_challenge | 2 | {threshold} | 2026-11-20 |" in markdown
    assert f"| Late | http_403 | 1 | {threshold + 7} | 2026-11-20 |" in markdown
    assert all(g["action"] in markdown for g in groups.values())


def test_persistent_failures_never_disclose_raw_diagnostics_or_invent_dates(tmp_path):
    secret = "https://example.edu/call?token=private"
    row = {"name": secret, "coverage_stage": "http_403 " + secret, "status": "failed",
           "last_success": secret, "error": secret, "consecutive_failures": 17}
    latest = {"mode": "full", "source_health": [row, None, dict(row, consecutive_failures=secret)],
              "quality": {"coverage_stages": {secret: 1, "http_403": 2, "tls_error": secret}}}
    (tmp_path / "scan-manifest.json").write_text(json.dumps(latest), encoding="utf-8")
    report = build_audit_report(tmp_path)
    assert report["source_scan"]["stages"] == {"http_403": 2}
    assert secret not in json.dumps(report) and secret not in render_markdown(report)
    assert "| Unidentified source | fetch_failed | — | 17 | — |" in render_markdown(report)
