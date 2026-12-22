from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar import programme_catalog, site_programme
from research_school_radar.localization_audit import localization_issues
from research_school_radar.site_assets import read_static_asset
from research_school_radar.site_topics import TOPIC_FACETS, render_topic_page


@pytest.fixture(autouse=True)
def catalogue_date(monkeypatch):
    class AsOf(date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 22)

    monkeypatch.setattr(programme_catalog, "date", AsOf)
    monkeypatch.setattr(site_programme, "date", AsOf)


def _edition(name, status, deadline):
    return {
        "id": name,
        "title": name,
        "deadline_status": status,
        "deadline": deadline,
        "start_date": "2027-06-12",
        "location": f"{name} venue",
        "financial_summary": f"{name} fee",
        "detail_path": f"opportunities/{name}.html",
    }


def _programme(slug, *editions):
    return {
        "id": f"programme:{slug}",
        "title": f"{slug} school",
        "slug": slug,
        "editions": list(editions),
    }


def test_topic_groups_link_to_the_open_edition_and_show_only_its_facts():
    mixed = _programme(
        "mixed",
        _edition("closed", "closed", "2026-10-01"),
        _edition("later", "open", "2027-04-10"),
        _edition("next", "open", "2027-01-20"),
    )
    programmes = [
        _programme("past", _edition("expired", "open", "2026-11-01")),
        _programme("pending", _edition("pending", "uncertain", "2027-01-01")),
        _programme("other", _edition("other", "open", "2027-03-12")),
        mixed,
    ]
    html = render_topic_page(TOPIC_FACETS[0], programmes, {})
    assert not localization_issues(html, read_static_asset("js/i18n.js"))
    doc = BeautifulSoup(html, "html.parser")
    assert "2 open · 1 archived · 1 unconfirmed" in doc.get_text()
    assert [node["id"] for node in doc.select(".topic-group")] == [
        "calls-open", "calls-uncertain", "calls-closed",
    ]
    assert all(doc.select_one(a["href"]) for a in doc.select('.subject-index a[href^="#"]'))
    assert len(doc.select("article")) == len(programmes)
    first = doc.select_one("#calls-open article")
    assert first.select_one("h3 a")["href"] == "../programmes/mixed.html"
    assert first.select_one(".card-actions a")["href"] == "../opportunities/next.html"
    assert "20 Jan 2027" in first.get_text()
    assert "next venue" in first.get_text() and "next fee" in first.get_text()
    assert "later venue" not in first.get_text() and "closed fee" not in first.get_text()
    assert not doc.select("#calls-uncertain .edition-deadline, #calls-closed .edition-deadline")


def test_single_edition_names_the_window_and_skips_duplicate_title_and_trends():
    edition = _edition("research", "open", "2027-01-20")
    edition.update(sessions=[{}, {}], end_date="2027-08-30", official_url="javascript:alert(1)")
    programme = _programme("research", edition)
    programme["summary"] = programme["title"]
    html = site_programme.render_programme_page(programme, {})
    assert not localization_issues(html, read_static_asset("js/i18n.js"))
    doc = BeautifulSoup(html, "html.parser")
    assert not doc.select(".programme-pattern, #summary-heading, .edition-name")
    assert "2 programme sessions · Overall window" in doc.get_text()
    assert "2 个可选时段 · 总体日期范围" in doc.get_text()
    assert not doc.select_one('a[href^="javascript:"]')
    assert doc.select_one(".edition-card a")["href"] == "../opportunities/research.html"


@pytest.mark.parametrize(
    "original,legacy,corrected",
    [
        ("AIT 培训（2027）", "AIT 培训（）", "AIT 培训"),
        ("OIST 学校（Qualia Structure，2027）", "OIST 学校（Qualia Structure，）", "OIST 学校（Qualia Structure）"),
        ("DESY 2027 年暑期学生研究项目", "DESY 年暑期学生研究项目", "DESY 暑期学生研究项目"),
        ("计算方法 (CAMP) 2027", "计算方法 (CAMP", "计算方法 (CAMP)"),
    ],
)
def test_history_repairs_only_generated_labels_without_changing_identity(original, legacy, corrected):
    edition = _edition("example", "closed", "2026-10-01")
    edition["title_zh"] = original
    raw = _programme("unchanged", edition)
    raw["title_zh"] = legacy
    assert programme_catalog.normalized_programme_title_zh(original) == corrected
    result = programme_catalog.build_programme_catalog([], {"programmes": [raw]})["programmes"][0]
    assert result["title_zh"] == corrected
    assert result["editions"][0]["title_zh"] == original
    assert result["id"] == raw["id"] and result["slug"] == raw["slug"]
    raw["title_zh"] = "主办方指定的项目名"
    assert programme_catalog.build_programme_catalog([], {"programmes": [raw]})["programmes"][0]["title_zh"] == raw["title_zh"]
