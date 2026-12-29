from bs4 import BeautifulSoup

from research_school_radar.site import write_site
from research_school_radar.site_integrity import validate_site


def test_pages_custom_domain_survives_a_fresh_release(tmp_path):
    write_site([], [], tmp_path)
    assert (tmp_path / "CNAME").read_text(encoding="ascii") == "summamap.com\n"
    for path, language in (("", "en"), ("en/", "en"), ("zh/", "zh")):
        doc = BeautifulSoup((tmp_path / path / "index.html").read_bytes(), "html.parser")
        assert doc.html["lang"].split("-")[0] == language
        assert doc.select_one('link[rel="canonical"]')["href"] == "https://summamap.com/" + ("zh/" if language == "zh" else "")
        other = "en" if language == "zh" else "zh"
        assert any(a["href"].endswith(other + "/") for a in doc.select("a[href]"))
    assert "Sitemap: https://summamap.com/sitemap.xml" in (tmp_path / "robots.txt").read_text(encoding="utf8")


def test_missing_or_wrong_pages_hostname_blocks_publication(tmp_path):
    write_site([], [], tmp_path)
    cname = tmp_path / "CNAME"
    for content in (None, "www.summamap.com\n", "summamap.com\nwrong.example\n"):
        if content is None:
            cname.unlink(missing_ok=True)
        else:
            cname.write_text(content, encoding="ascii")
        assert any("CNAME" in error for error in validate_site(tmp_path))
