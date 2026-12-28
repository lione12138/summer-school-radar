"""Offline regressions for slow scans crossing a date or year boundary."""
from datetime import date
import json
from pathlib import Path
import sys

import pytest

from research_school_radar import ai_output_validation, collect
from research_school_radar.ai_followup import _fetch_tasks
from research_school_radar.ai_page_filter import filter_llm_pages
from research_school_radar.collector_ihe import _pick_edition
from research_school_radar.llm_client import LLMClientConfig
from research_school_radar.llm_extract import build_llm_prompt, write_llm_sidecars
from research_school_radar.llm_validate import reconcile_temporal_status
from research_school_radar.models import Page, Source
from research_school_radar.parse import candidate_links
from research_school_radar.report import render_readme_section, write_report
from research_school_radar.review import with_current_normalization_review, write_review_queue
from research_school_radar.run_date import current_date, evaluation_date
from research_school_radar.semantic import SemanticChunk, write_semantic_sidecars
from research_school_radar.site_freshness import site_freshness
from test_ai_output_validation import _write_outputs


DAY = date(2001, 12, 31)
NEXT = date(2002, 1, 1)
CHUNK = SemanticChunk("https://example.edu/course", "Math winter school", "University", 0,
                      "Winter school 2001. Application deadline 31 December 2001.", 0.9)


def test_semantic_deepseek_report_and_review_dates_follow_the_scan(tmp_path):
    reports, site = tmp_path / "reports", tmp_path / "site"
    with evaluation_date(DAY):
        _, semantic = write_semantic_sidecars(
            [CHUNK], candidates=[], site_dir=site, reports_dir=reports, embedding_model="test", query="school",
        )
        _, llm = write_llm_sidecars([], site_dir=site, reports_dir=reports, config=LLMClientConfig())
        review = tmp_path / "review.json"
        write_review_queue(review, [])
        report = write_report([], reports)
        assert [p.name for p in (semantic, llm, report)] == [
            "2001-12-31.semantic.json", "2001-12-31.ai.json", "2001-12-31.md",
        ]
        for path in (semantic, llm, review):
            assert json.loads(path.read_text(encoding="utf-8"))["generated"] == DAY.isoformat()
        assert DAY.isoformat() in report.read_text(encoding="utf-8").splitlines()[0]
        assert DAY.isoformat() in render_readme_section([])
        assert with_current_normalization_review({}, [])["normalization_review"]["generated"] == DAY.isoformat()
        assert site_freshness(None).deadline_refresh_date == DAY


def test_ai_page_selection_prompt_and_status_share_an_inclusive_cutoff():
    edition = {"executionstartdate": DAY.isoformat(), "applicationenddate": DAY.isoformat()}
    extraction = {"registration_status": {"value": "open"}, "application_deadline": {"value": DAY.isoformat()}}
    with evaluation_date(DAY):
        assert filter_llm_pages([CHUNK], []).chunks == [CHUNK]
        assert f"Current date: {DAY.isoformat()}" in build_llm_prompt([CHUNK])
        assert reconcile_temporal_status(extraction)["registration_status"]["value"] == "open"
        assert _pick_edition([edition]) == edition
        with evaluation_date(NEXT):
            assert not filter_llm_pages([CHUNK], []).chunks
            assert reconcile_temporal_status(extraction)["registration_status"]["value"] == "closed"
            assert _pick_edition([edition]) is None
        assert current_date() == DAY


def test_listing_and_followup_workers_inherit_scan_date_but_keep_actual_fetch_date(monkeypatch):
    sources = [Source(str(i), f"https://example.edu/{i}", "1", "", "school") for i in range(3)]

    def fetch(source):
        return Page(source.url, current_date().isoformat(), "", "", source, NEXT)

    by_url = {s.url: s for s in sources}
    monkeypatch.setattr(collect, "fetch_source", fetch)
    with evaluation_date(DAY):
        listings, errors = collect.collect_sources(sources, max_workers=2)
        followup, warnings = _fetch_tasks(
            {url: set() for url in by_url}, by_url, fetcher=fetch, max_workers=2,
        )
    assert not errors and not warnings and len(listings) == len(followup) == 3
    assert {(p.title, p.fetched_at) for p in [*listings, *followup.values()]} == {(DAY.isoformat(), NEXT)}


@pytest.mark.parametrize(("url", "html", "expected"), [
    ("https://www.ictp.it/schools", """
     <article><a href="/math">Winter school</a><span class="dead-date">December 31, 2001</span>
     <span class="start-date">January 13, 2002</span></article>""", "https://www.ictp.it/math"),
    ("https://meetings.cshl.edu/courseshome.aspx", """
     <table><tr><td><a href="courses.aspx?course=c-math">Methods</a></td>
     <td>January</td><td>December 31, 2001</td></tr></table>""", "https://meetings.cshl.edu/courses.aspx?course=c-math"),
    ("https://www.datascienceschools.org/schools/", """
     <div class="timeline-item"><p class="year">2001</p><p class="meta">Summer School</p>
     <a href="https://indico.ictp.it/event/111/">Programme</a></div>""", "https://indico.ictp.it/event/111/"),
], ids=["ictp", "cshl", "codata"])
def test_a_link_budget_uses_the_scan_day_even_when_the_listing_was_fetched_later(url, html, expected):
    page = Page(url, "", "", html, Source("School", url, "1", "", "school"), NEXT)
    assert candidate_links(page) == []
    with evaluation_date(DAY):
        assert candidate_links(page) == [expected]
        assert page.fetched_at == NEXT


def test_validator_accepts_only_a_complete_scan_for_the_pinned_day(tmp_path, monkeypatch):
    _write_outputs(tmp_path)
    for path in tmp_path.glob("*.json"):
        payload = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps(dict(payload, generated=DAY.isoformat())), encoding="utf-8")
    (tmp_path / "scan-manifest.json").write_text(
        json.dumps({"mode": "full", "healthy": True, "generated": DAY.isoformat()}), encoding="utf-8",
    )
    (tmp_path / "candidates.json").write_text(json.dumps({"generated": DAY.isoformat()}), encoding="utf-8")
    args = ["check", "--site-dir", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", args)
    with evaluation_date(NEXT), pytest.raises(SystemExit, match="not from 2002-01-01"):
        ai_output_validation.main()
    monkeypatch.setattr(sys, "argv", [*args, "--scan-date", DAY.isoformat()])
    with evaluation_date(NEXT):
        ai_output_validation.main()
    for path in tmp_path.glob("*.json"):
        original = path.read_text(encoding="utf-8")
        path.write_text(original.replace(DAY.isoformat(), NEXT.isoformat()), encoding="utf-8")
        with pytest.raises(SystemExit, match="not from 2001-12-31"):
            ai_output_validation.main()
        path.write_text(original, encoding="utf-8")
    for mode, healthy in (("full", False), ("status-refresh", True)):
        (tmp_path / "scan-manifest.json").write_text(
            json.dumps({"mode": mode, "healthy": healthy, "generated": DAY.isoformat()}), encoding="utf-8",
        )
        with pytest.raises(SystemExit, match="healthy full scan"):
            ai_output_validation.main()


def test_quota_validation_rejects_private_or_mismatched_attempts(tmp_path, monkeypatch):
    _write_outputs(tmp_path)
    generated = json.loads((tmp_path / "semantic_chunks.json").read_text())["generated"]
    (tmp_path / "candidates.json").write_text(json.dumps({"generated": generated}))
    monkeypatch.setattr(sys, "argv", ["check", "--site-dir", str(tmp_path), "--scan-date", generated, "--brave-quota"])
    ai = {"brave_preflight": "quota_exhausted", "refinement_provider": "disabled",
          "broad_discovery_provider": "serper", "search_usage": {"stopped_http_status": {"brave": 402}}}
    manifest = {"mode": "full", "healthy": True, "generated": generated, "ai": ai}
    path = tmp_path / "scan-manifest.json"
    path.write_text(json.dumps(manifest))
    ai_output_validation.main()
    for change in [
        {"published": False}, {"ai": {}}, {"ai": dict(ai, refinement_provider="brave")},
        {"ai": dict(ai, broad_discovery_provider="brave+serper")},
        {"ai": dict(ai, search_usage={"stopped_http_status": {"brave": 402},
                                     "discovery": {"brave": {"attempted": 1}}})},
    ]:
        path.write_text(json.dumps({**manifest, **change}))
        with pytest.raises(SystemExit, match="AI output validation failed"):
            ai_output_validation.main()


def test_scan_scripts_pin_both_processes_to_the_same_day():
    root = Path(__file__).parents[1]
    windows = (root / "scripts/scan_and_publish.ps1").read_text(encoding="utf-8")
    workflow = (root / ".github/workflows/ai_scan.yml").read_text(encoding="utf-8")
    for command in ("cli scan", "ai_output_validation"):
        assert any(f"research_school_radar.{command} " in line and "--scan-date $scanDate" in line
                   for line in windows.splitlines())
    assert '"reports/$scanDate.md"' in windows
    assert workflow.count('--scan-date "$SCAN_DATE"') == 2
