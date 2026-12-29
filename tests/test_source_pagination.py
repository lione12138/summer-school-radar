"""Source pages work offline, with or without loading their optional search index."""
from hashlib import sha256
import json

from bs4 import BeautifulSoup

from research_school_radar.site_assets import read_static_asset
from research_school_radar.site_localization import read_i18n_contract, write_localized_page
from research_school_radar.site_localized_build import sitemap_pages
from research_school_radar.site_sources_page import write_source_directory


def _source(index):
    return {
        "name": f"Research school {index}",
        "url": f"https://research.example.edu/{index}",
        "health": {"status": "healthy", "extracted_records": index % 3,
                   "raw_error": "private diagnostics"},
        "notes": "Summer programme", "notes_zh": "暑研项目",
        "render": False, "enabled": index % 10 != 0,
    }


def _build(output, sources):
    i18n = read_static_asset("js/i18n.js")
    html = write_source_directory(output, sources, i18n_source=i18n)
    (output / "sources.html").write_text(html, encoding="utf-8")
    for language in ("en", "zh"):
        write_localized_page(output, html, language=language, filesystem_path="sources.html",
                             page_path="sources.html", i18n=read_i18n_contract(i18n))
    return BeautifulSoup(html, "html.parser")


def _parse(path):
    return BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")


def test_registry_pages_cover_each_url_once_in_every_language(tmp_path):
    sources = [_source(i) for i in range(101)]
    manual = {**_source(120), "check_manually": True}
    first = _build(tmp_path, [manual, *sources])
    assert first.select_one(".source-filters")["data-total"] == "101"
    assert first.select_one("#manual-sources a")["href"] == manual["url"]
    assert len(first.select(".source-row")) == 50
    assert sources[-1]["name"] not in first.get_text()
    index = first.select_one(".source-filters")["data-index"]
    sitemap = sitemap_pages(tmp_path)
    for prefix in ("", "zh/", "en/"):
        urls = []
        for number, filename in enumerate(("sources.html", "sources-2.html", "sources-3.html"), 1):
            page = _parse(tmp_path / prefix / filename)
            assert ((prefix + filename) in sitemap) == bool(prefix)
            assert page.select_one("link[rel=canonical]")["href"].endswith("/" + (prefix or "en/") + filename)
            assert page.select_one(".source-filters")["data-index"] == index
            assert len(page.select(".source-row")) == (1 if number == 3 else 50)
            assert page.select_one(".source-position").get_text(strip=True) == f"{number} / 3"
            assert bool(page.select_one('a[rel="next"][href]')) == (number < 3)
            assert bool(page.select_one('a[rel="prev"][href]')) == (number > 1)
            if number == 2:
                assert page.select_one('a[rel="prev"]')["href"] == "sources.html#source-title"
                assert page.select_one('a[rel="next"]')["href"] == "sources-3.html#source-title"
                if prefix:
                    other = "zh" if prefix == "en/" else "en"
                    assert page.select_one(".links .toggle[href]")["href"] == f"../{other}/sources-2.html"
            if prefix:
                assert ("暑研项目" in page.get_text()) == (prefix == "zh/")
            urls.extend(a["href"] for a in page.select(".source-row .source-name a"))
        assert urls == [source["url"] for source in sources]


def test_index_excludes_diagnostics_and_uses_a_content_hash(tmp_path):
    sources = [_source(i) for i in range(51)]
    sources[-1].update(enabled=True, url="javascript:alert(1)", name="<script>example</script>",
                       health={"status": "failed", "consecutive_failures": 7, "coverage_stage": "http_403"})
    first = _build(tmp_path, sources)
    index = first.select_one(".source-filters")["data-index"]
    path = tmp_path / "assets" / "data" / index
    raw = path.read_bytes()
    assert index == f"sources-{sha256(raw).hexdigest()[:16]}.json"
    assert b"private diagnostics" not in raw and b"javascript:" not in raw
    data = json.loads(raw)
    assert data["schema_version"] == 1 and data["page_size"] == 50
    assert len(data["sources"]) == 51
    last = data["sources"][-1]
    assert last["outcome"] == "failed" and last["persistent"] and last["url"] == ""
    assert last["notes"] == ["Summer programme", "暑研项目"]
    assert "HTTP 403" in data["labels"]["extraction_health"][last["extraction_health"]][1]
    page = _parse(tmp_path / "zh/sources-2.html")
    assert page.select_one(".source-name").get_text(strip=True) == last["name"]
    assert not page.select(".source-name script, .source-name a")
    sources[-1]["notes"] = "Changed"
    assert _build(tmp_path, sources).select_one(".source-filters")["data-index"] != index


def test_small_registry_does_not_need_an_index_and_cleans_obsolete_pages(tmp_path):
    sources = [_source(i) for i in range(50)]
    for prefix in ("", "zh/", "en/"):
        (tmp_path / prefix).mkdir(exist_ok=True)
        (tmp_path / prefix / "sources-2.html").write_text("stale", encoding="utf-8")
    unrelated = tmp_path / "sources-guide.html"
    unrelated.write_text("guide", encoding="utf-8")
    first = _build(tmp_path, sources)
    assert len(first.select(".source-row")) == 50
    assert not first.select(".source-pagination, [data-index], #source-row-template")
    assert not list(tmp_path.rglob("sources-2.html"))
    assert unrelated.read_text(encoding="utf-8") == "guide"
