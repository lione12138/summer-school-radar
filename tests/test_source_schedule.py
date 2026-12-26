import json
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest

from research_school_radar import cli
from research_school_radar.audit_report import build_audit_report, render_markdown
from research_school_radar.models import Source, Page
from research_school_radar.run_date import current_date, evaluation_date
from research_school_radar.scan_health import ScanHealthError, SourceCoverage, status_refresh_manifest
from research_school_radar.search import SearchResult
from research_school_radar.source_schedule import deferred_sources


START = date(2026, 12, 25)
SCHOOL = Source("School", "https://school.edu/summer-school/", "1", "global", "school", monthly_on_403=True)
FAILED = {
    "name": SCHOOL.name, "status": "failed", "coverage_stage": "http_403", "last_attempt": START.isoformat(),
    "last_success": "2026-10-25", "consecutive_failures": 8,
}


def test_only_the_reviewed_restricted_entries_opt_in():
    sources = cli._load_sources(Path("config/sources.yaml"))
    assert {s.name for s in sources if s.monthly_on_403} == {
        "DAAD Short Courses", "GESIS Summer School", "GESIS Fall Seminar in Computational Social Science",
        "GESIS Spring Seminar", "EITM Institute", "Lamont-Doherty", "AGU", "Argonne ATPESC", "MBL Courses",
        "CIFAR DLRL Summer School", "Summer School in Social Sciences Methods", "IHR History", "Alan Turing Institute",
    }


def test_only_reviewed_persistent_403s_with_a_dated_failure_can_wait():
    def deferred(source=SCHOOL, **updates):
        prior = {"mode": "full", "source_health": [{**FAILED, **updates}]}
        return deferred_sources([source], status_refresh_manifest(prior), today=START)

    assert deferred()[SCHOOL.name] == {**FAILED, "retry_url": SCHOOL.url, "deferred_until": "2027-01-24"}
    assert not deferred(replace(SCHOOL, url=SCHOOL.url + "2027/"), retry_url=SCHOOL.url)
    assert not deferred(replace(SCHOOL, monthly_on_403=False))
    assert not deferred(replace(SCHOOL, collector="api"))
    assert not deferred(status="healthy")
    assert not deferred(last_attempt="2026-12-26")
    assert not deferred(last_attempt=None)
    assert not deferred(stale_if_error=True)
    assert not deferred(coverage_stage="http_503")
    assert not deferred(consecutive_failures=4)
    assert not deferred(consecutive_failures="many")


def test_skips_do_not_lower_snapshot_protection():
    coverage = SourceCoverage(attempted=8, succeeded=6, deferred=2)
    assert coverage.success_ratio == 0.75
    with pytest.raises(ScanHealthError, match="6/10"):
        coverage.require_healthy()
    SourceCoverage(attempted=8, succeeded=7, deferred=2).require_healthy()
    with pytest.raises(ScanHealthError, match="No configured sources"):
        SourceCoverage(attempted=0, succeeded=0, deferred=2).require_healthy()


def test_monthly_retry_skips_discovery_and_preserves_observations_until_a_real_request(monkeypatch, tmp_path):
    live = [Source(str(i), f"https://uni.edu/{i}", "1", "global", "listing") for i in range(3)]
    seen = []

    def collect(sources, **kwargs):
        seen.append([s.name for s in sources])
        refuse = SCHOOL in sources and current_date() == START + timedelta(days=30)
        errors = ["School: 403 Client Error: Forbidden"] if refuse else []
        return [Page(s.url, "", "", "", s, current_date()) for s in sources if not refuse or s != SCHOOL], errors

    def search(_batch):
        return [SearchResult("School University Summer School 2027", SCHOOL.url, "Application deadline", "test")], []

    monkeypatch.setattr(cli, "_load_sources", lambda path: [SCHOOL, *live])
    monkeypatch.setattr(cli, "collect_sources", collect)
    monkeypatch.setattr(cli, "candidate_links", lambda *a, **kw: [SCHOOL.url])
    monkeypatch.setattr(cli, "run_discovery_queries", search)
    monkeypatch.setattr(cli, "fetch_discovery_page", lambda s: pytest.fail(s.url))
    monkeypatch.setattr(cli, "fetch_source", lambda s, **kw: pytest.fail(s.url))
    (tmp_path / "profile.yaml").write_text("{}", encoding="utf-8")
    (tmp_path / "queries.yaml").write_text("queries: {quality: [test]}", encoding="utf-8")
    path = tmp_path / "latest_scan_manifest.json"
    path.write_text(json.dumps({"mode": "full", "source_health": [FAILED]}), encoding="utf-8")

    def scan(elapsed):
        with evaluation_date(START + timedelta(days=elapsed)):
            cli.run_scan(tmp_path, tmp_path, tmp_path / "reports", tmp_path / "site",
                         generate_site=False, update_readme_latest=False, include_discovery=True)
        manifest = json.loads(path.read_text(encoding="utf-8"))
        row = next(item for item in manifest["source_health"] if item["name"] == SCHOOL.name)
        return manifest, row

    for elapsed in (1, 29):
        manifest, row = scan(elapsed)
        assert seen[-1] == ["0", "1", "2"]
        assert row == {**FAILED, "retry_url": SCHOOL.url, "deferred_until": "2027-01-24"}
        assert manifest["source_coverage"] == {
            "attempted": 3, "succeeded": 3, "failed": 0, "success_ratio": 1,
            "configured": 4, "deferred": 1, "configured_success_ratio": 0.75,
        }
        assert manifest["quality"]["coverage_stages"] == {"no_eligible_page": 3}
        assert manifest["quality"]["persistent_source_failures"] == [SCHOOL.name]
        assert manifest["ai"]["broad_discovery"]["registry_unavailable"] == 1
        (tmp_path / "scan-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        report = build_audit_report(tmp_path)
        assert report["source_scan"]["failed_sources"] == 0
        assert report["source_scan"]["observed_day_streaks"]["1"]["scanned"] == 3
        assert "Deferred after persistent HTTP 403 | 1" in render_markdown(report)
    _, retry = scan(30)
    assert SCHOOL.name in seen[-1] and "deferred_until" not in retry
    assert retry["last_attempt"] == "2027-01-24" and retry["consecutive_failures"] == 9
    assert retry["observed_days"]["failed"] == 2
    _, waiting = scan(31)
    assert waiting == {**retry, "deferred_until": "2027-02-23"}
    for elapsed in (60, 61):
        manifest, recovered = scan(elapsed)
        assert SCHOOL.name in seen[-1] and recovered["status"] == "healthy"
        assert "deferred_until" not in recovered and not recovered["consecutive_failures"]
        assert manifest["source_coverage"]["deferred"] == 0
