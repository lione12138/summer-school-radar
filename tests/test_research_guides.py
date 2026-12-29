from dataclasses import replace
from datetime import date
import json

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import sample_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.run_date import evaluation_date
from research_school_radar.site import write_site
from research_school_radar.site_integrity import validate_site
from research_school_radar.site_seo import SITE_URL


@pytest.fixture(autouse=True)
def build_date():
    with evaluation_date(date(2027, 1, 2)):
        yield


def school(i=1, **fields):
    url = f"https://example.edu/event-{i}"
    defaults = dict(
        identity_key=f"edition:{i}", programme_key=f"school-{i}", title=f"Hydrology Summer School {i}",
        organizer=f"University {i}", type="summer school", source_url=url, application_link=url + "/apply",
        location="Hanoi, Vietnam", start_date=date(2027, 7, 1), end_date=date(2027, 7, 11),
        deadline=date(2027, 3, 1), deadline_status="open", fee="Free registration", fee_eur=0,
        fee_evidence="Registration is free but compulsory.", funding_available=False, funding_scope="",
        funding_evidence="", funding_type=[], evidence_sources={}, evidence_excerpts={},
    )
    return apply_hard_filters(replace(sample_candidate({}), **{**defaults, **fields}), {})


def read(root, relative):
    return BeautifulSoup((root / relative).read_text(encoding="utf8"), "html.parser")


def test_guide_requires_public_fee_quote_not_just_zero(tmp_path):
    candidates = [
        school(), school(2, location="Nepal", type="research training", title="Mathematical Modelling",
                         fee_evidence="In all cases, there is no registration fee."),
        school(3, fee_evidence="No registration fee for scholarship recipients."),
        school(4, fee_evidence="The application fee is waived."),
        school(5, fee_evidence=""), school(6, location="London, United Kingdom"),
        school(7, fee="EUR 125", fee_eur=125), school(8, location="Global"),
        school(9, fee_evidence="No registration fee is waived."),
        school(10, deadline=date(2026, 12, 31), deadline_status="closed"),
    ]
    write_site(candidates, [], tmp_path)
    sitemap = (tmp_path / "sitemap.xml").read_text(encoding="utf8")
    llms = (tmp_path / "llms.txt").read_text(encoding="utf8")
    path = "guides/asia-free-registration.html"
    for lang in ("en", "zh"):
        url = SITE_URL + lang + "/" + path
        guide = read(tmp_path, lang + "/" + path)
        assert guide.select_one("link[rel=canonical]")["href"] == url
        assert url in sitemap and url in llms
        assert "2027" in guide.title.get_text()
        assert {a["data-edition"] for a in guide.select("article[data-edition]")} == {"edition:1", "edition:2"}
        assert {tag.get_text(strip=True) for tag in guide.select(".guide-format")} == (
            {"Summer school", "Research training"} if lang == "en" else {"暑校", "科研训练"}
        )
        assert len(guide.select('article a[href$="#evidence-fee"]')) == 2
        assert read(tmp_path, lang + "/index.html").find("a", href=path)
        assert read(tmp_path, lang + "/funding.html").find("a", href=path)
    assert read(tmp_path, "index.html").find("a", href="en/" + path)
    assert not validate_site(tmp_path, require_publish_clean=False)

    # Even another valid link on the same domain is not a substitute for the cited source.
    localized = tmp_path / "zh" / path
    localized.write_text(localized.read_text(encoding="utf8").replace(
        'href="https://example.edu/event-1"', 'href="https://example.edu/event-1/apply"'
    ), encoding="utf8")
    assert f"guide citation mismatch: zh/{path} edition:1" in validate_site(tmp_path, require_publish_clean=False)

    # A new build keeps the URL available, but removes stale links and thin pages from discovery.
    write_site([candidates[0]], [], tmp_path)
    assert path not in (tmp_path / "sitemap.xml").read_text(encoding="utf8")
    assert path not in (tmp_path / "llms.txt").read_text(encoding="utf8")
    assert not read(tmp_path, "zh/index.html").find("a", href=path)
    remaining = read(tmp_path, "zh/" + path)
    assert "noindex" in remaining.select_one("meta[name=robots]")["content"]
    assert len(remaining.select("article[data-edition]")) == 1
    assert not validate_site(tmp_path, require_publish_clean=False)


def test_europe_support_and_undergraduate_rules(tmp_path):
    europe = dict(location="Berlin, Germany", funding_available=True, funding_type=["travel"],
                  funding_evidence="Competitive travel grants are available.", funding_scope="Competitive travel grants.")
    ug = dict(type="summer_research_programme", title="Summer Undergraduate Research",
              target_level="undergraduate", location="Toronto, Canada")
    write_site([
        school(1, **europe), school(2, **europe, title="Spring School on Ecology"),
        school(3, **europe, type="training course", title="Hydrology course"),
        school(4, **ug, eligibility="Open to undergraduate students enrolled at Canadian universities."),
        school(5, **ug, eligibility="Applicants must already hold a bachelor's degree."),
        school(6, **ug, eligibility=""), school(7, eligibility="Open to undergraduate students."),
    ], [], tmp_path)
    eu = read(tmp_path, "zh/guides/europe-summer-schools.html")
    assert [a["data-edition"] for a in eu.select("article[data-edition]")] == ["edition:1"]
    assert eu.select_one('#competitive a[href$="#evidence-funding"]')
    assert "不保证" in eu.get_text()
    ug_page = read(tmp_path, "en/guides/undergraduate-research.html")
    assert [a["data-edition"] for a in ug_page.select("article[data-edition]")] == ["edition:4"]
    assert "Canadian universities" in ug_page.get_text()
    assert ug_page.select_one('article a[href$="#eligibility"]')
    assert not validate_site(tmp_path, require_publish_clean=False)
    api = json.loads((tmp_path / "api/opportunities.json").read_bytes())
    assert len(api["opportunities"]) > 2
    url = next(x["language_urls"]["en"] for x in api["opportunities"] if x["edition_id"] == "edition:4")
    detail = tmp_path / url.removeprefix(SITE_URL)
    detail.write_text(detail.read_text(encoding="utf8").replace('id="eligibility"', ''), encoding="utf8")
    assert f"missing guide eligibility: {url}" in validate_site(tmp_path, require_publish_clean=False)
