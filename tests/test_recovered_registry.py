"""Regression checks for the December 2026 source health review."""
from datetime import date
from pathlib import Path

import pytest

from research_school_radar.cli import _load_sources
from research_school_radar.collector_us_modules import SISG_URL, module_candidates
from research_school_radar.models import Page, Source
from research_school_radar.page_validation import require_content_page
from research_school_radar.scan_quality import build_scan_quality


def test_2027_sisg_weekday_blocks_preserve_evidence_and_do_not_leak_dates():
    def table(course):
        return f"""<table><thead><tr><th>Courses</th><th>Instructors</th></tr></thead>
            <tbody><tr><td><a href="/sisg-module-{course}/">{course}: Statistical Genetics</a></td>
            <td><a href="/people/">Instructor</a></td></tr></tbody></table>"""

    first = "BLOCK 1: Tue June 1 – Wed June 2, 2027"
    second = "Wed June 2 – Fri June 4, 2027"
    html = (
        f"<h4>{first}</h4>{table('IG1')}{table('unlabelled')}"
        f"<h4>{second}</h4>{table('PE2')}"
        f"<h4>Student mini-symposium</h4>{table('symposium')}"
    )
    source = Source("Georgia Tech SISG", SISG_URL, "1", "North America", "research_training_provider")
    page = Page(SISG_URL, "Courses", "", html, source, date(2026, 12, 23))
    candidates = module_candidates(page, {}, "sisg")
    assert [(c.start_date, c.end_date, c.duration_days) for c in candidates] == [
        (date(2027, 6, 1), date(2027, 6, 2), 2),
        (date(2027, 6, 2), date(2027, 6, 4), 3),
    ]
    assert [c.duration_evidence for c in candidates] == [first, second]
    assert all(c.evidence_sources["duration_evidence"] == SISG_URL for c in candidates)
    assert all(c.funding_available is None and c.deadline is None for c in candidates)
    counts = build_scan_quality(candidates, [], [source], [])["per_source"][source.name]
    assert counts["extracted_records"] == 2 and counts["public_open_records"] == 0


@pytest.mark.parametrize("title", ["CrowdSec Challenge", "Human Verification"])
def test_access_challenge_is_a_failed_fetch_even_when_http_status_is_200(title):
    with pytest.raises(ValueError, match="access challenge"):
        require_content_page(f"<title>{title}</title><p>Waiting...</p>")
    require_content_page("<title>ACSPRI</title><p>Course in Challenging Methods</p>")


def test_relocated_sources_use_current_series_pages_and_essex_native_trust():
    sources = _load_sources(Path(__file__).resolve().parents[1] / "config" / "sources.yaml")
    by_name = {s.name: s for s in sources}
    expected = {
        "ACAN Neuroscience": "https://www.ans.org.au/acan-applications/",
        "ICIMOD": "https://www.icimod.org/latest/events/",
        "CODATA-RDA Data Schools": "https://www.datascienceschools.org/schools/",
        "Essex Summer School": "https://www.essex.ac.uk/short-courses/social-science-data-analysis",
        "CIFAR DLRL Summer School": "https://dlrl.ca/",
    }
    for name, url in expected.items():
        assert by_name[name].url == url
        assert sum(s.url == url for s in sources) == 1
    assert by_name["ICIMOD"].blocked_link_domains == ["servir.icimod.org"]
    assert by_name["Essex Summer School"].tls_trust == "system"
    assert by_name["Essex Summer School"].evidence_urls["application"] == "https://essexsummerschool.com/new-application/"
