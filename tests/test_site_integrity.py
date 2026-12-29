from __future__ import annotations

from xml.etree import ElementTree

from bs4 import BeautifulSoup

from research_school_radar.extract import sample_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.site import write_site
from research_school_radar.site_integrity import INTERNAL_ARTIFACTS, validate_site
from research_school_radar.site_seo import SITE_URL


PROFILE = {
    "preferred_topics": ["hydrology"],
    "hard_filters": {
        "minimum_duration_days": 4,
        "require_funding_or_low_fee": True,
        "allow_online_only": False,
        "require_open_deadline": True,
    },
    "financial_access": {"maximum_unfunded_fee_eur": 400},
    "priority_regions": ["continental Europe"],
}


def _published_site(tmp_path):
    candidate = apply_hard_filters(sample_candidate(PROFILE), PROFILE)
    write_site([candidate], [], tmp_path)
    for name in INTERNAL_ARTIFACTS:
        (tmp_path / name).unlink(missing_ok=True)


def test_generated_public_site_passes_integrity_validation(tmp_path) -> None:
    _published_site(tmp_path)

    assert validate_site(tmp_path) == []


def test_sitemap_advertises_only_indexable_canonical_translations(tmp_path):
    _published_site(tmp_path)
    sitemap = ElementTree.parse(tmp_path / "sitemap.xml")
    listed = {node.text for node in sitemap.findall(".//{*}loc")}
    assert {SITE_URL, SITE_URL + "zh/"} <= listed
    assert SITE_URL + "en/" not in listed
    assert not any(url.endswith("/saved.html") for url in listed)
    for name in ("explore.html", "library.html", "sources.html"):
        en, zh = SITE_URL + "en/" + name, SITE_URL + "zh/" + name
        assert {en, zh} <= listed and SITE_URL + name not in listed
        for prefix in ("", "en", "zh"):
            doc = BeautifulSoup((tmp_path / prefix / name).read_text(encoding="utf8"), "html.parser")
            expected = zh if prefix == "zh" else en
            assert doc.select_one("link[rel=canonical]")["href"] == expected
            assert doc.select_one('meta[property="og:url"]')["content"] == expected
            assert {a["hreflang"]: a["href"] for a in doc.select("link[hreflang]")} == {
                "en": en, "zh-Hans": zh, "x-default": en,
            }
            assert doc.select_one("meta[name=description]")["content"] != doc.title.get_text()


def test_sitemap_fails_closed_and_exclusions_still_have_their_links_checked(tmp_path):
    _published_site(tmp_path)
    xml = tmp_path / "sitemap.xml"
    extra = ["", "en/", "zh/saved.html"]
    markup = "".join(f"<url><loc>{SITE_URL}{p}</loc></url>" for p in extra)
    xml.write_text(xml.read_text(encoding="utf8").replace("zh/library.html", "en/library.html")
                   .replace("</urlset>", markup + "</urlset>"), encoding="utf8")
    saved = tmp_path / "saved.html"
    saved.write_text(saved.read_text(encoding="utf8").replace("</body>", '<a href="bad.html">X</a></body>'),
                     encoding="utf8")
    errors = validate_site(tmp_path)
    assert "duplicate sitemap URL: /" in errors
    assert "missing sitemap URL: zh/library.html" in errors
    assert "noncanonical sitemap URL: en/" in errors
    assert "noindex sitemap URL: zh/saved.html" in errors
    assert "broken internal reference: saved.html -> bad.html" in errors


def test_integrity_rejects_unverified_offers_and_wrong_event_urls(tmp_path):
    _published_site(tmp_path)
    target = next((tmp_path / "en/opportunities").glob("*.html"))
    markup = '<script type="application/ld+json">{"@type":"EducationEvent","offers":{"price":0}}</script>'
    target.write_text(target.read_text(encoding="utf8").replace("</head>", markup + "</head>"), encoding="utf8")
    errors = validate_site(tmp_path)
    assert f"unsupported event offer: en/opportunities/{target.name}" in errors
    assert f"event URL mismatch: en/opportunities/{target.name}" in errors


def test_integrity_validation_finds_broken_internal_link_and_public_build_artifact(tmp_path) -> None:
    _published_site(tmp_path)
    index = tmp_path / "index.html"
    index.write_text(
        index.read_text(encoding="utf-8").replace('href="zh/"', 'href="missing/"'),
        encoding="utf-8",
    )
    (tmp_path / "candidates.json").write_text("{}", encoding="utf-8")

    errors = validate_site(tmp_path)

    assert any("broken internal reference" in error for error in errors)
    assert "internal build artifact is public: candidates.json" in errors


def test_integrity_rejects_a_root_page_missing_the_english_listings(tmp_path) -> None:
    _published_site(tmp_path)
    index = tmp_path / "index.html"
    index.write_text(index.read_text(encoding="utf-8").replace("data-status=", "data-missing="), encoding="utf-8")
    assert "root and English homepage editions differ" in validate_site(tmp_path)
