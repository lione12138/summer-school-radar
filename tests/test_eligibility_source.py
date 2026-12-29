from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import sample_candidate
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_archive_detail import refresh_archive_detail
from research_school_radar.site_assets import read_static_asset
from research_school_radar.site_detail import eligibility_source_url, render_opportunity_detail
from research_school_radar.site_localization import localize_html, read_i18n_contract


MAIN = "https://example.edu/guide-applying"
FAQ = "https://example.edu/eligibility?track=summer&year=2027#applicants"


@pytest.fixture
def candidate():
    with evaluation_date(date(2026, 12, 29)):
        yield replace(
            sample_candidate({}), source_layer="1", source_url=MAIN, application_link="https://example.edu/apply",
            eligibility="Current undergraduate students.", eligibility_zh="在读本科生。",
            evidence_sources={"eligibility": FAQ}, evidence_excerpts={},
        )


@pytest.mark.parametrize(("language", "label"), [
    ("en", "Check the official eligibility requirements"), ("zh", "查看官网申请资格说明"),
])
def test_summary_only_links_to_eligibility_page_without_creating_a_quote(candidate, language, label):
    assert eligibility_source_url(candidate) == FAQ
    page = BeautifulSoup(localize_html(
        render_opportunity_detail(candidate), language=language,
        page_path="opportunities/school.html", root_prefix="../../",
        i18n=read_i18n_contract(read_static_asset("js/i18n.js")),
    ), "html.parser")
    link = page.select_one("#eligibility a.eligibility-source")
    assert link["href"] == FAQ and label in link.get_text()
    assert "noopener" in link["rel"]
    assert not page.select_one("#evidence-eligibility, #eligibility blockquote")
    assert page.select_one('#official-source a[href="' + MAIN + '"]')


@pytest.mark.parametrize("origin", [
    "", MAIN, MAIN + "?utm_source=promo", "https://other.edu/eligibility", "https://example.edu:8080/faq",
    "http://example.edu/faq", "https://unrelated.edu@example.edu/faq", "javascript:alert(1)", "https://[invalid",
])
def test_no_secondary_link_for_missing_redundant_or_unsafe_source(candidate, origin):
    row = replace(candidate, evidence_sources={"eligibility": origin})
    assert eligibility_source_url(row) == MAIN
    doc = BeautifulSoup(render_opportunity_detail(row), "html.parser")
    assert not doc.select_one("#eligibility a.eligibility-source")


def test_discovery_requires_verified_quoted_supplement(candidate):
    row = replace(candidate, source_layer="discovery", discovery_verified=True)
    assert eligibility_source_url(row) == MAIN
    quote = "Applicants must be enrolled as undergraduate students."
    row = replace(row, evidence_excerpts={"eligibility": quote})
    assert eligibility_source_url(replace(row, discovery_verified=False)) == MAIN
    assert eligibility_source_url(row) == FAQ
    doc = BeautifulSoup(render_opportunity_detail(row), "html.parser")
    assert doc.select_one("#eligibility a.eligibility-source")["href"] == FAQ
    proof = doc.select_one("#evidence-eligibility blockquote")
    assert proof["cite"] == FAQ and proof.get_text(strip=True) == quote


def test_missing_eligibility_or_unsafe_main_source(candidate):
    assert eligibility_source_url(replace(candidate, eligibility="", eligibility_zh="")) == MAIN
    assert eligibility_source_url(replace(candidate, source_url="javascript:alert(1)")) == ""


def test_archived_eligibility_link_survives_but_open_guide_links_retire(candidate, tmp_path):
    from research_school_radar.guide_selection import UNDERGRADUATE

    target = tmp_path / "archive.html"
    target.write_text(render_opportunity_detail(candidate, related_guides=[UNDERGRADUATE]), encoding="utf8")
    edition = {"detail_path": "opportunities/archive.html", "deadline": "2026-01-10",
               "deadline_status": "closed", "source_url": MAIN}
    programme = {"title": candidate.title, "organizer": candidate.organizer, "slug": "archive"}
    for _ in range(2):
        assert refresh_archive_detail(target, edition, programme)
        doc = BeautifulSoup(target.read_text(encoding="utf8"), "html.parser")
        assert doc.select_one("#eligibility .eligibility-source")["href"] == FAQ
        assert not doc.select_one(".related-guides")
