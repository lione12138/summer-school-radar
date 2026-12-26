from bs4 import BeautifulSoup
import pytest

from research_school_radar.site_assets import read_static_asset
from research_school_radar.site_localization import localize_html, read_i18n_contract
from research_school_radar.site_sources_page import render_sources_page


def localized_directory(sources, lang):
    return BeautifulSoup(localize_html(
        render_sources_page(sources), language=lang, page_path="sources.html", root_prefix="../",
        i18n=read_i18n_contract(read_static_asset("js/i18n.js")),
    ), "html.parser")


@pytest.mark.parametrize("lang, empty_label", [("en", "No candidates (1)"), ("zh", "未提取到候选（1）")])
def test_source_totals_exclude_manual_and_disabled_sources_and_distinguish_missing_counts(lang, empty_label):
    directory = localized_directory([
        {"name": "School listing", "health": {"status": "healthy", "scanner_records": 0, "extracted_records": 4}},
        {"name": "Empty site", "health": {"status": "healthy", "extracted_records": 0, "consecutive_empty_scans": 7}},
        {"name": "Fetch failed", "health": {"status": "failed", "extracted_records": 0}},
        {"name": "Not measured", "health": {"status": "healthy", "scanner_records": 0}},
        {"name": "New listing"},
        {"name": "Disabled", "enabled": False, "health": {"status": "healthy", "extracted_records": 1}},
        {"name": "Manual", "check_manually": True},
    ], lang)
    rows = directory.select(".source-row")
    assert [row["data-outcome"] for row in rows] == ["records", "empty", "failed", "unknown", "unknown", "disabled"]
    assert [int(item.get_text()) for item in directory.select(".source-key dd")] == [1, 1, 1, 2]
    assert directory.select_one("#source-state [value=empty]").get_text(strip=True) == empty_label
    assert rows[0].select_one(".source-extracted").get_text(strip=True).endswith("4")
    assert rows[1].select_one(".source-extracted").get_text(strip=True).endswith("0")
    assert "7" in rows[1].select_one("details").get_text()
    assert all("—" in row.select_one(".source-extracted").get_text() for row in rows[2:])
    assert len(directory.select("#manual-sources tbody tr")) == 1
    assert directory.select_one(".source-filters").has_attr("hidden")
    assert not directory.select_one(".registry-table").has_attr("hidden")


def test_empty_directory_does_not_present_an_unmeasured_coverage_chart():
    directory = localized_directory([], "zh")
    assert not directory.select_one(".coverage-bar")
    assert not directory.select_one("#source-empty").has_attr("hidden")
    assert "暂无扫描日期" in directory.select_one(".source-meta").get_text()


@pytest.mark.parametrize("lang, label, option", [
    ("en", "Retry scheduled", "Retry scheduled (1)"), ("zh", "等待复查", "等待复查（1）"),
])
def test_scheduled_retries_keep_previous_failures_out_of_current_results(lang, label, option):
    previous = {"status": "failed", "coverage_stage": "http_403", "consecutive_failures": 8,
                "last_attempt": "2026-12-25", "deferred_until": "2027-01-24",
                "scanner_records": 27, "public_open_records": 17}
    directory = localized_directory([
        {"name": "Waiting", "health": previous},
        {"name": "Current failure", "health": {"status": "failed", "coverage_stage": "http_403"}},
        {"name": "Disabled", "enabled": False, "health": previous},
    ], lang)
    assert [int(item.get_text()) for item in directory.select(".source-key dd")] == [0, 0, 1, 0, 1]
    assert directory.select_one("#source-state [value=deferred]").get_text(strip=True) == option
    assert directory.select_one(".coverage-bar .coverage-deferred")["style"] == "flex-grow: 1"
    assert len(directory.select('tr[data-outcome="failed"]')) == 1
    row = directory.select_one('tr[data-source-state="attention"][data-outcome="deferred"][data-persistent]')
    assert label in row.select_one(".source-health").get_text()
    assert "—" in row.select_one(".source-extracted").get_text()
    details = [x.get_text(strip=True) for x in row.select("details dd")]
    assert all(term in details[1] for term in ("HTTP 403", "2026-12-25", "2027-01-24"))
    assert details[2:4] == ["—", "—"]


def test_coverage_details_distinguish_listing_and_extraction_failures_without_raw_errors():
    sources = [
        {"name": "Listing", "health": {"status": "healthy", "extracted_records": 0,
         "consecutive_empty_scans": 3, "coverage_stage": "no_eligible_page"}},
        {"name": "Details", "health": {"status": "healthy", "extracted_records": 0,
         "consecutive_empty_scans": 1, "coverage_stage": "no_extraction", "extraction_pages": 4}},
        {"name": "Denied", "health": {"status": "failed", "coverage_stage": "http_403"}},
        {"name": "Empty catalogue", "health": {"status": "healthy", "extracted_records": 0,
                                                "coverage_stage": "listing_empty"}},
    ]
    directory = localized_directory(sources, "zh")
    assert len(directory.select("tr[data-repeated-empty]")) == 1
    assert directory.select_one("option[value=repeated-empty]").get_text(strip=True).endswith("（1）")
    assert "未找到可供提取的项目页" in directory.get_text()
    assert "已检查 4 个页面" in directory.get_text()
    assert "HTTP 403" in directory.get_text()
    assert "目录明确显示暂无结果" in directory.get_text()
    assert "4 pages" in localized_directory(sources, "en").get_text()


def test_repeated_failure_link_targets_only_enabled_sources_over_the_threshold():
    directory = localized_directory([
        {"name": "New failure", "health": {"consecutive_failures": 1}},
        {"name": "Ongoing failure", "health": {"consecutive_failures": 5}},
        {"name": "Disabled", "enabled": False, "health": {"consecutive_failures": 6}},
    ], "zh")
    assert len(directory.select('[data-outcome="failed"]')) == 2
    assert [row.get_text(strip=True) for row in directory.select("[data-persistent] th")] == ["Ongoing failure"]
    assert directory.select_one("option[value=persistent]").get_text(strip=True).endswith("（1）")


@pytest.mark.parametrize("language, target, label, tag", [
    ("en", "zh", "中文", "zh-Hans"), ("zh", "en", "EN", "en"),
])
def test_language_switch_is_a_direct_link_outside_the_collapsible_menu(language, target, label, tag):
    switch = localized_directory([], language).select_one(".topbar .links > a.toggle")
    assert switch["href"] == f"../{target}/sources.html"
    assert switch["lang"] == switch["hreflang"] == tag
    assert switch.get_text(strip=True) == label
    assert switch["aria-label"]
