from bs4 import BeautifulSoup
import pytest

from research_school_radar.site_assets import read_static_asset
from research_school_radar.site_language_selector import render_language_selector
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


def test_language_choices_are_explicit_accessible_links():
    root = BeautifulSoup(render_language_selector({}), "html.parser")
    assert not root.select_one("meta[http-equiv=refresh]")
    choices = root.select(".language-options a")
    assert [(item["href"], item["lang"]) for item in choices] == [("en/", "en"), ("zh/", "zh-Hans")]
    for choice in choices:
        for attr in ("aria-labelledby", "aria-describedby"):
            assert all(choice.find(id=token) for token in choice[attr].split())
