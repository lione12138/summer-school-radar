from datetime import date, timedelta

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import sample_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.site_assets import read_static_asset
from research_school_radar.site_detail import render_opportunity_detail
from research_school_radar.site_localization import localize_html, read_i18n_contract


def _edition(language, state):
    profile = {"hard_filters": {"minimum_duration_days": 3}, "preferred_topics": []}
    record = sample_candidate(profile)
    record.source_layer = "1"
    record.funding_available = True
    record.application_link = "https://example.org/apply"
    record.source_url = "https://example.org/school"
    record.deadline_evidence = "Registration deadline on the official call."
    record.evidence_sources = {"deadline_evidence": "https://example.org/evidence"}
    record = apply_hard_filters(record, profile)
    record.deadline_status = state
    if state == "closed":
        record.deadline = date.today() - timedelta(days=1)
    if state == "open":
        record.detail_sections = [{
            "heading": "Travel", "heading_zh": "交通",
            "text": "Arrange your own trip.", "text_zh": "交通自理。",
            "source_url": "https://example.org/travel",
        }]
    html = render_opportunity_detail(record, programme_href="../programmes/school.html")
    return BeautifulSoup(localize_html(
        html, language=language, page_path="opportunities/school.html", root_prefix="../../",
        i18n=read_i18n_contract(read_static_asset("js/i18n.js")),
    ), "html.parser")


@pytest.mark.parametrize(("language", "label"), [("en", "Eligibility"), ("zh", "申请条件")])
def test_detail_navigation_uses_visible_sections_and_original_sources(language, label):
    page = _edition(language, "open")
    assert page.select_one('.detail-jumps a[href="#eligibility"]').get_text(strip=True) == label
    assert page.select_one('.detail-jumps a[href="#programme-content-1"]')
    for link in page.select(".detail-jumps a, .detail-start"):
        assert len(page.select(link["href"])) == 1
    assert page.select_one("#official-source .evidence-item[open] blockquote")["cite"] == "https://example.org/evidence"
    assert page.select_one(".detail-actions .primary")["href"] == "https://example.org/apply"
    assert page.select_one(".mobile-actions .cal-menu a[download]")


@pytest.mark.parametrize("state", ["closed", "uncertain"])
def test_inactive_edition_keeps_evidence_and_history_without_application_controls(state):
    page = _edition("zh", state)
    assert not page.select(".mobile-actions, .detail-actions, .cal, .jump-programme")
    assert page.select_one('#official-source a[href="https://example.org/school"]')
    assert page.select_one('.detail-links a[href="../programmes/school.html"]')
    assert page.select_one("#snapshot-title").get_text(strip=True) == "本届信息"
    if state == "closed":
        assert page.select_one('.detail-links a[href="../index.html#programme-library"]')
        assert "已结束" in page.select_one(".decision-card .note").get_text()
    else:
        assert "尚未核实" in page.select_one(".decision-card .note").get_text()
