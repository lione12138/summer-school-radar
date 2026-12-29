from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import sample_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import ProgrammeSession
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_archive_detail import refresh_archive_detail
from research_school_radar.site_assets import read_static_asset
from research_school_radar.site_detail import render_opportunity_detail
from research_school_radar.site_localization import localize_html, read_i18n_contract


@pytest.fixture
def school():
    with evaluation_date(date(2026, 12, 20)):
        profile = {"hard_filters": {"minimum_duration_days": 3}, "preferred_topics": []}
        candidate = sample_candidate(profile)
        candidate.source_layer = "1"
        candidate.application_link = candidate.source_url + "/apply"
        candidate.deadline = date(2027, 2, 18)
        candidate.deadline_evidence = "Apply by 18 February 2027."
        candidate.fee_evidence = "Registration costs EUR 300."
        candidate.funding_evidence = "Competitive travel grants for selected students."
        yield apply_hard_filters(candidate, profile)


def _page(html, language="en"):
    return BeautifulSoup(localize_html(
        html, language=language, page_path="opportunities/school.html", root_prefix="../../",
        i18n=read_i18n_contract(read_static_asset("js/i18n.js")),
    ), "html.parser")


@pytest.mark.parametrize(("language", "label", "button"), [
    ("en", "Applications open", "Application details"),
    ("zh", "开放申请", "申请说明与入口"),
])
def test_status_refresh_and_official_citations_are_static_and_separate(school, language, label, button):
    doc = _page(render_opportunity_detail(school), language)
    status = doc.select_one("main .application-status")
    assert label in status.get_text(strip=True)
    assert status.time["datetime"] == "2026-12-20"
    assert doc.select_one(".deadline-value time")["datetime"] == "2027-02-18"
    for link in doc.select(".detail-actions .primary, .mobile-actions .primary"):
        assert button in link.get_text(strip=True) and link["href"] == school.application_link
    assert doc.select_one("#official-source > a")["href"] == school.source_url
    for field in ("deadline", "fee", "funding"):
        jump = doc.select_one(f'.evidence-links a[href="#evidence-{field}"]')
        evidence = doc.select_one(jump["href"])
        assert evidence.blockquote["cite"] == evidence.a["href"] == school.source_url
    assert doc.select_one("#evidence-1").get_text(strip=True) == doc.select_one("#evidence-deadline summary").get_text(strip=True)
    if language == "zh":
        assert "不保证" in doc.select_one(".status-badge").get_text()


def test_missing_quotes_and_dates_do_not_get_links_or_machine_dates(school):
    school.deadline = None
    school.deadline_status = "uncertain"
    school.deadline_evidence = school.funding_evidence = school.fee_evidence = ""
    school.evidence_excerpts.clear()
    doc = _page(render_opportunity_detail(school))
    assert not doc.select(".evidence-links, .deadline-value time, .cal, .detail-actions")
    assert "Unconfirmed" in doc.select_one(".application-status").get_text()


def test_partial_session_window_identifies_the_last_deadline(school):
    school.sessions = [
        ProgrammeSession("A", date(2027, 1, 20), date(2027, 1, 24), date(2026, 12, 1)),
        ProgrammeSession("B", date(2027, 4, 21), date(2027, 4, 26), school.deadline),
    ]
    doc = _page(render_opportunity_detail(school))
    assert "session" in doc.select_one("main .application-status").get_text()
    assert "Latest session deadline" in doc.select_one(".decision-facts").get_text()
    assert doc.select_one(".deadline-value time")["datetime"] == school.deadline.isoformat()
    assert len(doc.select("details.session-list li")) == 2


@pytest.mark.parametrize(("state", "label"), [("uncertain", "待核实"), ("closed", "已结束")])
def test_retained_page_preserves_field_fragments_but_never_reopens(school, tmp_path, state, label):
    school.duration_evidence = ""
    school.evidence_excerpts.pop("duration", None)
    target = tmp_path / "school.html"
    target.write_text(render_opportunity_detail(school), encoding="utf8")
    edition = {"detail_path": "opportunities/school.html", "deadline": school.deadline.isoformat(),
               "deadline_status": state, "source_url": school.source_url}
    programme = {"title": school.title, "organizer": school.organizer, "slug": "school"}
    with evaluation_date(date(2026, 12, 23)):
        for _ in range(2):
            assert refresh_archive_detail(target, edition, programme)
            doc = _page(target.read_text(encoding="utf8"), "zh")
            status = doc.select_one("main .application-status")
            assert label in status.get_text() and status.time["datetime"] == "2026-12-23"
            assert doc.select_one(".deadline-value time")["datetime"] == "2027-02-18"
            assert doc.select_one("#evidence-fee a")["href"] == school.source_url
            assert not doc.select(".detail-actions, .mobile-actions, .cal")
