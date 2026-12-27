from dataclasses import replace
from datetime import date, timedelta

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import sample_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.site import write_site
from research_school_radar.site_paths import candidate_detail_href
from research_school_radar.site_assets import STATIC_ROOT
from research_school_radar.site_history import archive_display_copy


@pytest.fixture(scope="module")
def ui_site(tmp_path_factory):
    output = tmp_path_factory.mktemp("site-ui")
    profile = {"hard_filters": {"minimum_duration_days": 3}, "preferred_topics": []}
    current = sample_candidate(profile)
    current.source_layer = "1"
    current.funding_available = True
    current.funding_type = ["accommodation support"]
    current.funding_evidence = "Accommodation is covered for accepted participants. <script>unsafe()</script>"
    current.title_zh = "研究训练学校"
    current = apply_hard_filters(current, profile)
    assert current.fully_qualified
    closed = replace(current, title="Previous Research School", title_zh="往届研究训练学校",
                     identity_key="ui-closed", source_url="https://example.org/previous",
                     deadline=date.today() - timedelta(days=2), deadline_status="closed")
    closed = apply_hard_filters(closed, profile)
    sources = [
        {"name": "Problem source", "url": "https://example.org/health", "enabled": True,
         "health": {"status": "failed", "consecutive_failures": 8, "scanner_records": 12}},
        {"name": "Disabled source", "enabled": False},
    ]
    write_site([current, closed], [], output, sources=sources)
    return output, current


def test_localized_cards_keep_readable_status_and_separate_library(ui_site):
    output, _ = ui_site
    for lang, expected in (("en", "Funding offered"), ("zh", "提供资助")):
        soup = BeautifulSoup((output / lang / "index.html").read_text(encoding="utf-8"), "html.parser")
        assert soup.select_one(".card-status").get_text(strip=True) == expected
        assert soup.select_one("#programme-library") is None
        library = BeautifulSoup((output / lang / "library.html").read_text(encoding="utf-8"), "html.parser")
        assert library.find_parent(id="opportunities") is None
        card = library.select_one(".library-card")
        assert card.select_one("h3 a")["href"] == card.select_one(".card-actions a")["href"]
        assert library.select_one("#library-search") is not None
        assert soup.select_one(".nav-menu .menu-links a") is not None
        assert soup.select_one(".links > a.toggle") is not None
        assert soup.select_one("#how").find_parent("details", class_="home-information") is not None


def test_directory_switches_only_reference_available_sections(ui_site):
    output, _ = ui_site
    for lang, deadline in (("en", "Deadline"), ("zh", "截止日期")):
        soup = BeautifulSoup((output / lang / "index.html").read_text(encoding="utf-8"), "html.parser")
        tabs = soup.select(".browse-switch a[data-view]")
        assert tabs[0]["data-view"] == "open" and tabs[0]["href"] == "explore.html"
        for tab in tabs:
            path, _, anchor = tab["href"].partition("#")
            target = BeautifulSoup((output / lang / path).read_text(encoding="utf-8"), "html.parser")
            if anchor:
                assert target.find(id=anchor)
            else:
                assert target.select_one(f'.browse-switch a[href="{path}"][aria-current="page"]')
        assert not soup.select_one('[data-view="upcoming"]')
        assert int(tabs[0].select_one(".view-count").get_text()) == len(soup.select("tr[data-edition]"))
        assert soup.select_one(".call-deadline .deadline-label").get_text(strip=True) == deadline
        assert soup.select_one(".call-deadline .cal-menu a[download]")
        assert soup.select_one(".call-title a")["href"] == soup.select_one(".card-actions .primary")["href"]


def test_archive_labels_do_not_treat_session_times_or_enrolment_caps_as_location_or_fee(ui_site):
    _, current = ui_site
    raw = replace(current, location="15:00 – 17:00", location_zh="15:00 – 17:00",
                  fee="The course is limited to 20 participants", fee_eur=None)
    shown = archive_display_copy(raw)
    assert shown.location_zh == "地点待确认"
    assert shown.fee == ""
    assert raw.location == "15:00 – 17:00" and "20 participants" in raw.fee
    ordinary = replace(raw, location="Paris", location_zh="巴黎", fee="EUR 200, limited to 20 places")
    assert archive_display_copy(ordinary) is ordinary


def test_directory_assets_preserve_fonts_and_licenses(ui_site):
    output, _ = ui_site
    assert (output / "assets" / "observatory.svg").is_file()
    for name in ("SourceSerif4", "NotoSerifSC"):
        font = output / "assets" / "fonts" / f"{name}.woff2"
        assert font.read_bytes() == (STATIC_ROOT / "fonts" / font.name).read_bytes()
        assert font.read_bytes().startswith(b"wOF2")
        assert "SIL OPEN FONT LICENSE" in font.with_name(f"{name}-OFL.txt").read_text(encoding="utf-8")


def test_detail_preserves_escaped_evidence_in_open_field_sections(ui_site):
    output, current = ui_site
    soup = BeautifulSoup((output / "zh" / candidate_detail_href(current)).read_text(encoding="utf-8"), "html.parser")
    assert soup.select(".evidence-item")
    assert all(item.has_attr("open") for item in soup.select(".evidence-item"))
    evidence = soup.select(".evidence-item")[-1].select_one("blockquote")
    assert evidence.get_text() == current.funding_evidence
    assert evidence.find("script") is None
    assert "住宿资助" in soup.select_one(".decision-value").get_text()
    assert "accommodation support" not in soup.select_one(".decision-value").get_text()
    # The date is shown once in the decision facts, not repeated inside the action group.
    assert current.deadline.isoformat() not in soup.select_one(".detail-actions").get_text()
    assert soup.select_one(".cal-menu a[download]") is not None


def test_source_details_keep_all_fields_and_distinguish_disabled_sources(ui_site):
    output, _ = ui_site
    soup = BeautifulSoup((output / "zh/sources.html").read_text(encoding="utf-8"), "html.parser")
    row = soup.select_one('.source-row[data-source-state="attention"]')
    assert "Problem source" in row.get_text()
    assert "持续故障" in row.get_text()
    assert row.select_one(".source-details").get("open") is None
    assert "8" in row.select_one(".source-details").get_text()
    assert "12" in row.select_one(".source-details").get_text()
    disabled = soup.select_one('.source-row[data-source-state="disabled"]')
    assert "从未" in disabled.select_one(".source-success").get_text()
    assert "从未" in row.select_one(".source-success").get_text()
    assert "<span" not in soup.get_text()
    english = BeautifulSoup((output / "en/sources.html").read_text(encoding="utf-8"), "html.parser")
    assert "Never" in english.select_one(".source-success").get_text()
    assert "从未" not in english.get_text()
