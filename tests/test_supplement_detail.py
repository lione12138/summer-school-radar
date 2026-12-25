from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.evidence import record_origin
from research_school_radar.extract import sample_candidate
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_archive_detail import refresh_archive_detail
from research_school_radar.site_assets import read_static_asset
from research_school_radar.site_detail import render_opportunity_detail
from research_school_radar.site_localization import localize_html, read_i18n_contract


SCHOOL = "https://example.org/school"
QUOTES = {
    "deadline": ("/apply", "Apply by 22 February 2027."),
    "duration": ("/schedule", "The course runs from 23 April to 3 May 2027."),
    "fee": ("", "The registration fee is EUR 300."),
    "funding": ("/support?lang=en&year=2027", "Travel grants are competitive."),
    "eligibility": ("/faq#who", "MSc & PhD students with <3 years of experience may apply."),
}


@pytest.fixture
def school():
    with evaluation_date(date(2026, 12, 24)):
        row = sample_candidate({"hard_filters": {"minimum_duration_days": 3}, "preferred_topics": []})
        row.source_layer = "discovery"
        row.discovery_verified = True
        row.source_url = SCHOOL
        row.application_link = SCHOOL + "/apply"
        row.eligibility = "Graduate students"
        row.eligibility_zh = "研究生"
        yield row


@pytest.mark.parametrize(("language", "labels"), [
    ("en", ["Application deadline", "Duration", "Fee evidence", "Funding evidence", "Eligibility evidence"]),
    ("zh", ["申请截止日期", "时长", "费用依据", "资助依据", "申请资格依据"]),
])
def test_field_quotes_and_links_survive_localization_and_archiving(school, tmp_path, language, labels):
    for key, (path, text) in QUOTES.items():
        record_origin(school, key, SCHOOL + path)
        school.evidence_excerpts[key] = text
    school.evidence_excerpts["audit_note"] = "private metadata"
    school.evidence_sources["audit_note"] = SCHOOL + "/private"
    html = render_opportunity_detail(school)
    target = tmp_path / "school.html"
    target.write_text(html, encoding="utf-8")
    edition = {"detail_path": "opportunities/school.html", "deadline_status": "closed"}
    programme = {"title": school.title, "organizer": school.organizer, "slug": "school"}
    assert refresh_archive_detail(target, edition, programme)
    for version in (html, target.read_text(encoding="utf-8")):
        assert "private metadata" not in version and "/private" not in version
        page = BeautifulSoup(localize_html(
            version, language=language, page_path=edition["detail_path"], root_prefix="../../",
            i18n=read_i18n_contract(read_static_asset("js/i18n.js")),
        ), "html.parser")
        items = page.select("#official-source .evidence-item")
        assert [item.summary.get_text(strip=True) for item in items] == labels
        for item, (path, text) in zip(items, QUOTES.values()):
            assert item.blockquote.get_text(strip=True) == text
            assert item.blockquote["cite"] == item.a["href"] == SCHOOL + path
            assert "noopener" in item.a["rel"]


@pytest.mark.parametrize(("language", "label"), [
    ("en", "How to apply for this track"), ("zh", "该方向的申请步骤"),
])
def test_only_verified_track_instructions_are_shown_and_archived(school, tmp_path, language, label):
    quote = "Foothills Track Application Link Create an account first. Apply at the Foothills Track Link."
    school.evidence_excerpts["application_instructions"] = quote
    record_origin(school, "application_instructions", school.application_link)
    assert quote not in render_opportunity_detail(school)
    school.identity_key = "discovery-track:foothills:2027"
    html = render_opportunity_detail(school)
    target = tmp_path / "track.html"
    target.write_text(html, encoding="utf-8")
    edition = {"detail_path": "opportunities/track.html", "deadline_status": "closed"}
    programme = {"title": school.title, "organizer": school.organizer, "slug": "foothills"}
    assert refresh_archive_detail(target, edition, programme)
    for version in (html, target.read_text(encoding="utf-8")):
        doc = BeautifulSoup(localize_html(
            version, language=language, page_path=edition["detail_path"], root_prefix="../../",
            i18n=read_i18n_contract(read_static_asset("js/i18n.js")),
        ), "html.parser")
        block = next(item for item in doc.select(".evidence-item") if item.summary.get_text(strip=True) == label)
        assert block.blockquote.get_text(strip=True) == quote
        assert block.blockquote["cite"] == block.a["href"] == school.application_link
    school.discovery_verified = False
    assert quote not in render_opportunity_detail(school)


@pytest.mark.parametrize("origin", [
    "", "javascript:alert(1)", "https://[invalid", "http://example.org/faq", "https://other.org/faq",
])
def test_unusable_supplement_is_not_attributed_to_the_main_page(school, origin):
    school.evidence_excerpts["eligibility"] = "Unverified eligibility quote"
    record_origin(school, "eligibility", origin)
    html = render_opportunity_detail(school)
    assert "Unverified eligibility quote" not in html
    assert 'data-i18n="detail.eligibility.evidence"' not in html


def test_legacy_evidence_and_editorial_eligibility_remain_separate(school):
    school.deadline_evidence = "Legacy deadline quote"
    school.evidence_sources = {"deadline_evidence": SCHOOL + "/legacy"}
    school.evidence_excerpts = {"eligibility": "  "}
    page = BeautifulSoup(render_opportunity_detail(school), "html.parser")
    assert school.eligibility in page.select_one("#eligibility").get_text()
    assert not page.select_one('[data-i18n="detail.eligibility.evidence"]')
    first = page.select_one(".evidence-item")
    assert first.blockquote.get_text(strip=True) == school.deadline_evidence
    assert first.blockquote["cite"] == first.a["href"] == SCHOOL + "/legacy"


def test_eligibility_quote_fills_an_empty_summary_as_plain_text(school):
    school.eligibility = school.eligibility_zh = ""
    text = "Applications are open to <b>PhD</b> students."
    record_origin(school, "eligibility", SCHOOL + "/requirements")
    school.evidence_excerpts["eligibility"] = text
    page = BeautifulSoup(render_opportunity_detail(school), "html.parser")
    for selector in ("#eligibility .lang-en", "#eligibility .lang-zh", ".evidence-item:last-of-type blockquote"):
        item = page.select_one(selector)
        assert item.get_text(strip=True) == text
        assert not item.find("b")
