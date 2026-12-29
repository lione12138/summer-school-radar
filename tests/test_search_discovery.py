from dataclasses import replace
from datetime import date, timedelta
from urllib.robotparser import RobotFileParser

import pytest
from bs4 import BeautifulSoup

from research_school_radar.extract import sample_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.run_date import current_date, evaluation_date
from research_school_radar.site import write_site
from research_school_radar.site_integrity import validate_site
from research_school_radar.site_seo import SITE_URL, robots_txt


@pytest.fixture(autouse=True)
def build_day():
    with evaluation_date(date(2026, 12, 29)):
        yield


def test_search_and_training_have_distinct_crawl_policies():
    parser = RobotFileParser()
    parser.parse(robots_txt().splitlines())
    for bot in ("OAI-SearchBot", "ChatGPT-User", "Claude-SearchBot", "Claude-User", "PerplexityBot",
                "Perplexity-User", "Googlebot", "bingbot", "Baiduspider"):
        assert parser.can_fetch(bot, SITE_URL + "zh/funding.html"), bot
    for bot in ("GPTBot", "ClaudeBot", "Google-Extended", "CCBot", "Applebot-Extended"):
        assert not parser.can_fetch(bot, SITE_URL + "en/explore.html"), bot


def _doc(path):
    return BeautifulSoup(path.read_text(encoding="utf8"), "html.parser")


def test_funding_answers_have_citable_examples_and_separate_dates(tmp_path):
    sample = sample_candidate({})
    grant = replace(
        sample, title="Competitive School", title_zh="竞争性资助暑校", identity_key="current:grant",
        funding_available=True, funding_evidence="Competitive travel grants are available.",
        funding_scope="Competitive travel grants.", fee="", fee_eur=None,
        source_url="https://example.org/official", application_link="https://example.org/application",
    )
    closed = replace(sample, title="Closed School", identity_key="expired:school",
                     deadline=current_date() - timedelta(days=2), deadline_status="closed")
    items = [apply_hard_filters(c, {}) for c in (grant, closed)]
    write_site(items, [], tmp_path, scan_manifest={"mode": "full", "generated": "2025-12-01"})
    index = (tmp_path / "llms.txt").read_text(encoding="utf8")
    assert SITE_URL + "api/opportunities.json" in index
    assert "Closed School" not in index and "candidates.json" not in index
    sitemap = (tmp_path / "sitemap.xml").read_text(encoding="utf8")
    for lang, caveat in (("en", "not guaranteed"), ("zh", "不保证")):
        path = f"{lang}/funding.html"
        assert SITE_URL + path in index and SITE_URL + path in sitemap
        guide = _doc(tmp_path / path)
        assert guide.select_one('link[rel="canonical"]')["href"] == SITE_URL + path
        assert guide.select_one('time[datetime="2025-12-01"]')
        assert guide.select_one(f'time[datetime="{current_date()}"]')
        assert caveat in guide.select_one("#competitive").get_text()
        cards = guide.select("#competitive article")
        assert len(cards) == 1
        assert cards[0].select_one('a[href="https://example.org/official"]')
        assert not cards[0].select_one('a[href="https://example.org/application"]')
        assert cards[0].select_one('a[href$="#official-source"]')
        assert "Closed School" not in guide.get_text()
        assert _doc(tmp_path / lang / "index.html").select_one('a[href="funding.html"]')
    assert _doc(tmp_path / "index.html").select_one('a[href="en/funding.html"]')
    assert not validate_site(tmp_path, require_publish_clean=False)
    guide_path = tmp_path / "en/funding.html"
    guide_path.write_text(guide_path.read_text(encoding="utf8").replace(
        "https://example.org/official", "https://example.org/application"), encoding="utf8")
    detail_path = tmp_path / "zh" / cards[0].select_one("h3 a")["href"]
    detail_path.write_text(detail_path.read_text(encoding="utf8").replace(
        'href="#evidence-deadline"', 'href="#evidence-missing"'), encoding="utf8")
    errors = validate_site(tmp_path, require_publish_clean=False)
    assert any("funding guide citation mismatch" in e for e in errors)
    assert any("missing evidence anchor" in e for e in errors)


def test_search_integrity_rejects_stale_navigation_or_blocked_search(tmp_path):
    write_site([], [], tmp_path)
    doc = _doc(tmp_path / "zh/funding.html")
    assert not doc.select("article")
    assert "暂无" in doc.get_text()
    (tmp_path / "llms.txt").write_text("https://example.org", encoding="utf8")
    (tmp_path / "robots.txt").write_text("User-agent: *\nDisallow: /", encoding="utf8")
    errors = validate_site(tmp_path, require_publish_clean=False)
    assert any("llms.txt" in error for error in errors)
    assert any("robots.txt" in error for error in errors)
