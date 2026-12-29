import json
from urllib.parse import unquote

from bs4 import BeautifulSoup

from research_school_radar.site_history import refresh_retained_editions
from research_school_radar.site_localization import localize_html
from research_school_radar.site_seo import OG_IMAGE, SITE_URL


def test_retained_event_follows_its_canonical_url_on_domain_change(tmp_path):
    old = "https://lione12138.github.io/summer-school-radar/"
    path = "opportunities/saarbr%C3%BCcken-2026.html"
    target = tmp_path / unquote(path)
    target.parent.mkdir()
    official = "https://example.org/school?ref=" + old
    photo = "https://example.org/photos/og-image.png"
    event = {
        "@type": "EducationEvent",
        "url": old + path,
        "mainEntityOfPage": old + path,
        "image": [old + "og-image.png", photo],
        "sameAs": official,
        "offers": {"url": official},
    }
    target.write_text(
        f'<script type="application/ld+json">{json.dumps(event)}</script>'
        '<header class="detail-header"><span class="status-badge">Open</span></header>',
        encoding="utf-8",
    )
    edition = {"id": "test:2026", "detail_path": path, "deadline_status": "closed", "official_url": official}
    programme = {"title": "School", "organizer": "University", "slug": "school", "editions": [edition]}
    for _ in range(2):  # The next scheduled build also seeds its archive from the prior release.
        refresh_retained_editions(tmp_path, [programme], [])
        original = target.read_text(encoding="utf-8")
        for language in ("", "en", "zh"):
            html = localize_html(
                original, language=language, page_path=path, root_prefix="../../", i18n={},
            ) if language else original
            doc = BeautifulSoup(html, "html.parser")
            data = json.loads(doc.select_one('script[type="application/ld+json"]').string)
            canonical = doc.select_one('link[rel="canonical"]')["href"]
            assert canonical == SITE_URL + (language + "/" if language else "") + path
            assert data["url"] == data["mainEntityOfPage"] == canonical
            assert data["image"] == [OG_IMAGE, photo]
            assert data["sameAs"] == official
            assert "offers" not in data
