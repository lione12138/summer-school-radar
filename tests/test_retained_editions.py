from dataclasses import replace
from datetime import date, timedelta
import json

from bs4 import BeautifulSoup

from research_school_radar import programme_catalog, site_programme
from research_school_radar.extract import sample_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.programme_catalog import catalogue_deadline_status
from research_school_radar.site import write_site
from research_school_radar.site_home_page import render_site
from research_school_radar.site_integrity import validate_site
from research_school_radar.site_paths import candidate_detail_href
from research_school_radar.site_seo import SITE_URL


def _school(number, deadline):
    profile = {
        "preferred_topics": ["hydrology"],
        "financial_access": {"maximum_unfunded_fee_eur": 400, "approximate_currency_to_eur": {"EUR": 1}},
    }
    sample = sample_candidate(profile)
    url = f"https://example.org/school-{number}"
    school = replace(
        sample, identity_key=f"hydrology:{number}", title=f"Hydrology Research School {number}",
        source_url=url, application_link=url, source_layer="1", deadline=deadline,
        deadline_status="closed" if deadline < date.today() else "open",
        topic_keywords=["hydrology"], funding_available=False, funding_type=[], funding_evidence="",
        deadline_evidence=f"Apply by {deadline}", fee="EUR 300", fee_eur=300,
    )
    return apply_hard_filters(school, profile)


def test_previous_open_calls_expire_or_require_rechecking_on_every_public_surface(tmp_path, monkeypatch):
    today = date.today()
    expiring = _school(1, today)
    later = _school(2, today + timedelta(days=30))
    write_site([expiring, later], [], tmp_path)
    expired_path = candidate_detail_href(expiring)
    assert "cal-menu" in (tmp_path / expired_path).read_text(encoding="utf-8")

    class Tomorrow(date):
        @classmethod
        def today(cls):
            return today + timedelta(days=1)

    monkeypatch.setattr(programme_catalog, "date", Tomorrow)
    monkeypatch.setattr(site_programme, "date", Tomorrow)
    write_site([], [], tmp_path)
    records = json.loads((tmp_path / "api/programmes.json").read_text(encoding="utf-8"))["programmes"]
    assert {p["latest_edition"]["id"]: p["latest_edition"]["deadline_status"] for p in records} == {
        expiring.identity_key: "closed", later.identity_key: "uncertain",
    }
    for language, closed, pending, counts in [
        ("en", "applications closed", "Application status unconfirmed", "0 open · 1 archived · 1 unconfirmed"),
        ("zh", "申请已结束", "申请状态待核实", "开放 0 · 历史 1 · 待核实 1"),
    ]:
        root = tmp_path / language
        home = BeautifulSoup((root / "index.html").read_text(encoding="utf-8"), "html.parser")
        library = BeautifulSoup((root / "library.html").read_text(encoding="utf-8"), "html.parser")
        assert [a["href"] for a in library.select(".library-card h3 a")] == [expired_path]
        assert counts in home.select_one(".topic-link-card").get_text()
        topic = (root / "topics/environment-earth.html").read_text(encoding="utf-8")
        assert counts in topic and pending in topic
        for programme in records:
            edition = programme["latest_edition"]
            status = closed if edition["id"] == expiring.identity_key else pending
            detail = BeautifulSoup((root / edition["detail_path"]).read_text(encoding="utf-8"), "html.parser")
            assert status in detail.select_one(".status-badge").get_text()
            assert status in detail.select_one("meta[name=description]")["content"]
            sitemap = (tmp_path / "sitemap.xml").read_text(encoding="utf-8")
            for path in (edition["detail_path"], f"programmes/{programme['slug']}.html"):
                assert (f"{SITE_URL}{language}/{path}" in sitemap) == (status == closed)
                doc = BeautifulSoup((root / path).read_text(encoding="utf-8"), "html.parser")
                assert ("noindex" in doc.select_one("meta[name=robots]")["content"]) == (status == pending)
            assert not detail.select(".cal, [data-i18n='detail.why']")
            assert "Apply by" in detail.select_one(".evidence-item").get_text()
            assert status in (root / "programmes" / (programme["slug"] + ".html")).read_text(encoding="utf-8")
    assert not validate_site(tmp_path, require_publish_clean=False)


def test_history_uses_last_selectable_session_and_inclusive_deadline():
    edition = {
        "deadline_status": "open", "deadline": "2027-06-09", "start_date": "2027-06-01",
        "sessions": [{"start_date": "2027-06-01"}, {"start_date": "2027-06-11"}],
    }
    assert catalogue_deadline_status(edition, as_of=date(2027, 6, 9)) == "open"
    assert catalogue_deadline_status(edition, as_of=date(2027, 6, 9), retained=True) == "uncertain"
    assert catalogue_deadline_status(edition, as_of=date(2027, 6, 10)) == "closed"
    assert catalogue_deadline_status(dict(edition, deadline=None), as_of=date(2027, 6, 11)) == "closed"


def test_full_library_paginates_after_searching_all_editions():
    schools = [_school(number, date.today() - timedelta(days=1)) for number in range(1, 18)]
    home = BeautifulSoup(render_site(schools, []), "html.parser")
    cards = home.select(".library-card")
    assert len(cards) == 17
    assert any("hydrology research school 17" in card["data-search"] for card in cards)
    assert home.select_one("#library-pagination #library-next")
    assert home.select_one("#opportunities .library-card") is None
    assert home.select_one("select#library-year")
    assert all(card.get("data-year") == str(schools[0].start_date.year) for card in cards)


def test_legacy_detail_rebuild_preserves_bilingual_content_and_evidence_without_reviving_actions(tmp_path):
    school = _school(8, date.today())
    write_site([school], [], tmp_path)
    path = tmp_path / candidate_detail_href(school)
    path.write_text("""
        <header class="detail-header"><span class="status-badge">Open</span></header>
        <h2 data-i18n="detail.eligibility">Who should apply</h2>
        <p><span class="lang-en">PhD applicants</span><span class="lang-zh">博士生</span></p>
        <section><h2 data-i18n="detail.source">Official source</h2>
        <p><span class="lang-en">Tuition &amp; meals included.</span></p></section>
        <a class="cal" href="https://example.org/stale">Old calendar</a>
        <script type="application/ld+json">{"@type":"Event","offers":{"price":"300"}}</script>
    """, encoding="utf-8")
    for _ in range(2):
        write_site([], [], tmp_path)
        for lang, audience in (("en", "PhD applicants"), ("zh", "博士生")):
            doc = BeautifulSoup((tmp_path / lang / path.relative_to(tmp_path)).read_text(encoding="utf-8"), "html.parser")
            assert doc.select_one(".detail-jumps [href='#official-source']")
            assert audience in doc.select_one("#eligibility").get_text()
            assert [item.get_text(strip=True) for item in doc.select("blockquote")] == ["Tuition & meals included."]
            assert not doc.select(".cal,.detail-actions,.mobile-apply")
            assert "offers" not in json.loads(doc.select_one('script[type="application/ld+json"]').string)
            assert "Application deadline" not in doc.select_one(".deadline-value").get_text()


def test_orphan_and_missing_pages_offer_valid_routes_without_indexing(tmp_path):
    orphan = tmp_path / "opportunities" / "stale-alias.html"
    orphan.parent.mkdir()
    orphan.write_text('<a class="cal" href="https://example.org/stale">Old calendar</a>', encoding="utf-8")
    write_site([], [], tmp_path)
    for page in (orphan, tmp_path / "zh" / orphan.relative_to(tmp_path), tmp_path / "404.html"):
        doc = BeautifulSoup(page.read_text(encoding="utf-8"), "html.parser")
        assert len(doc.select('meta[name=robots]')) == 1
        assert "noindex" in doc.select_one('meta[name=robots]')["content"]
        assert doc.select_one(".notice-links") and not doc.select(".cal")
    assert {a["href"] for a in doc.select(".notice-links a")} == {SITE_URL + "en/", SITE_URL + "zh/"}
    assert all(link["href"].startswith(SITE_URL) for link in doc.select("link[rel=stylesheet]"))
