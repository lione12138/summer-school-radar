from dataclasses import replace
from datetime import date
import json
from urllib.parse import unquote
from xml.etree import ElementTree

import pytest

from research_school_radar.extract import sample_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.programme_catalog import edition_identity
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_feed import render_feed
from research_school_radar.site_paths import candidate_detail_href
from research_school_radar.site_public_api import public_api_payload
from research_school_radar.site_seo import SITE_URL


@pytest.fixture
def school():
    with evaluation_date(date(2027, 1, 5)):
        profile = {"preferred_topics": ["hydrology"], "financial_access": {"maximum_unfunded_fee_eur": 400}}
        item = apply_hard_filters(sample_candidate(profile), profile)
        yield replace(item, identity_key="école:2027", application_link="https://example.org/register?track=A&year=2027")


def test_citation_contract_separates_source_application_and_status_dates(school):
    manifest = {
        "mode": "status-refresh",
        "generated": "2027-01-04",
        "source_scan": {"mode": "full", "generated": "2027-01-02", "private": "secret marker"},
    }
    payload = public_api_payload([school], scan_manifest=manifest)
    assert payload["generated"] == payload["deadline_refresh_date"] == "2027-01-05"
    assert payload["source_scan_date"] == "2027-01-02"
    assert "secret marker" not in json.dumps(payload)
    assert public_api_payload([school])["source_scan_date"] is None
    record, = payload["opportunities"]
    assert record["url"] == record["language_urls"]["x-default"] == SITE_URL + candidate_detail_href(school)
    assert record["source_url"] == school.source_url
    assert record["application_url"] == record["official_url"] == school.application_link
    citation = payload["_citation"]
    assert citation["detail"] == {"en": "language_urls.en", "zh-Hans": "language_urls.zh-Hans"}
    assert citation["source"] == "source_url" and citation["apply"] == "application_url"


def _rss_item(school, paths):
    result = render_feed([school], duration=str, public_location=str, topics_label=str, detail_paths=paths)
    item, = ElementTree.fromstring(result).findall("channel/item")
    return item


def test_feed_uses_published_paths_only_while_preserving_external_link_and_guid(school):
    path = "opportunities/%C3%A9cole-revised-2027.html"
    item = _rss_item(school, {edition_identity(school): path})
    assert item.findtext("link") == school.application_link
    assert item.findtext("guid") == school.identity_key
    assert item.findtext("{urn:summa:edition}id") == edition_identity(school)
    links = item.findall('{http://www.w3.org/2005/Atom}link[@rel="alternate"]')
    assert len(links) == 2
    assert {link.get("hreflang"): link.get("href") for link in links} == {
        "en": SITE_URL + "en/" + path, "zh-Hans": SITE_URL + "zh/" + path,
    }


@pytest.mark.parametrize("path", [None, "https://other.test/", "opportunities/%2e%2e/private.html", "saved.html"])
def test_feed_does_not_guess_links(school, path):
    paths = {edition_identity(school): path} if path else {"other-edition": candidate_detail_href(school)}
    assert _rss_item(school, paths).find("{http://www.w3.org/2005/Atom}link") is None


def test_generated_feed_alternates_match_indexable_language_versions(school, tmp_path):
    from research_school_radar.site import write_site

    write_site([school], [], tmp_path, scan_manifest={"mode": "full", "generated": "2027-01-03"})
    api = json.loads((tmp_path / "api/opportunities.json").read_text(encoding="utf-8"))
    assert api["source_scan_date"] == "2027-01-03"
    locations = {unquote(tag.text) for tag in ElementTree.parse(tmp_path / "sitemap.xml").findall(".//{*}loc")}
    feeds = [ElementTree.parse(path) for path in tmp_path.glob("feed*.xml")]
    rows = [row for feed in feeds for row in feed.findall("channel/item")]
    assert rows
    for row in rows:
        links = row.findall('{http://www.w3.org/2005/Atom}link[@rel="alternate"]')
        assert len(links) == 2
        assert all(unquote(tag.get("href")) in locations for tag in links)
