from __future__ import annotations

import json
from typing import Any, Callable
from urllib.parse import quote
from xml.sax.saxutils import escape

from .models import Candidate
from .site_paths import candidate_detail_href
from .site_assets import read_static_asset, render_template
from .urls import safe_external_url


PAGES_DOMAIN = "summamap.com"
SITE_URL = f"https://{PAGES_DOMAIN}/"
OG_IMAGE = SITE_URL + "og-image.png"
SITE_TITLE = "Funded Summer Schools, Winter Schools & Research Training | Summa"
DATA_LICENSE = "CC BY 4.0"
DATA_LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
SITE_DESCRIPTION = (
    "Find funded and affordable summer schools, winter schools, and research training "
    "with verified deadlines, fees, funding, and links to official academic sources."
)

# A stable, distinctive marker baked into every generated artifact. Searching the
# web for it surfaces sites that have copied this content wholesale.
CANARY = "SSR-CANON-7q3v9x2k8m4w"

# Search indexing and user-requested retrieval are separate from training.
SEARCH_BOTS = ("OAI-SearchBot", "ChatGPT-User", "PerplexityBot", "Perplexity-User", "Claude-SearchBot", "Claude-User")
BLOCKED_BOTS = (
    "GPTBot",
    "CCBot",
    "Google-Extended",
    "anthropic-ai",
    "ClaudeBot",
    "Claude-Web",
    "Bytespider",
    "Amazonbot",
    "Applebot-Extended",
    "cohere-ai",
    "Diffbot",
    "Omgilibot",
    "ImagesiftBot",
    "FacebookBot",
    "meta-externalagent",
)


def robots_txt() -> str:
    search = "".join(f"User-agent: {bot}\nAllow: /\n\n" for bot in SEARCH_BOTS)
    blocked = "".join(f"User-agent: {bot}\nDisallow: /\n\n" for bot in BLOCKED_BOTS)
    return f"{search}{blocked}User-agent: *\nAllow: /\nSitemap: {SITE_URL}sitemap.xml\n"


def llms_txt(guide_links: str = "") -> str:
    """A small public navigation aid. Time-sensitive facts live in the directory."""
    return f"""# Summa

> Research schools and short research programmes. Summa is an independent directory.
> Each edition links to its organizer's original announcement and application information.

## Current opportunities

- [English directory]({SITE_URL}en/explore.html): Open applications across disciplines.
- [中文项目目录]({SITE_URL}zh/explore.html): 当前开放的暑校、冬校和短期科研项目。
- [Funding and fees]({SITE_URL}en/funding.html): Support offered, competitive awards and participant costs.
- [资助与费用指南]({SITE_URL}zh/funding.html): 资助条件、费用和官方证据。
{guide_links}
## Sources and dates

- [Public opportunity data]({SITE_URL}api/opportunities.json): Edition records in English and Chinese.
- [Coverage]({SITE_URL}en/sources.html): Monitored institutions and collection limits.
- [Methodology]({SITE_URL}#how): How Summa selects programmes.
- [Previous editions]({SITE_URL}en/library.html): Historical information for closed applications.
- [Canonical URLs]({SITE_URL}sitemap.xml): English and simplified Chinese pages.
- [Data attribution]({SITE_URL}DATA-LICENSE.txt): {DATA_LICENSE}.

The API separates the source_scan_date from the deadline_refresh_date. Only application_status
open denotes an open call. Sessions can have different deadlines and eligibility rules.
The edition links in language_urls (en and zh-Hans) include an #official-source section.
The organizer's source_url documents the offer. The application_url may point to a separate form.
Competitive support is conditional. Free registration alone says nothing about travel or lodging.
"""


def data_license_text() -> str:
    return (
        "Summa — data license\n"
        "==================================\n\n"
        f"Canonical source: {SITE_URL}\n\n"
        "The compiled listings on this site (the opportunity tables, public API,\n"
        "and the RSS feed) are licensed under Creative Commons Attribution 4.0\n"
        f"(CC BY 4.0): {DATA_LICENSE_URL}\n\n"
        "You may reuse them, including commercially, provided you give credit to\n"
        f"Summa and link back to {SITE_URL}.\n\n"
        "The project's source code is licensed separately under the GNU AGPL-3.0.\n\n"
        f"Marker: {CANARY}\n"
    )


def sitemap_xml(pages: list[str]) -> str:
    urls = "".join(
        f"  <url><loc>{escape(quote(SITE_URL + page, safe=':/%'))}</loc></url>\n" for page in dict.fromkeys(pages)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{urls}"
        "</urlset>\n"
    )


def canonical_path(path: str) -> str:
    """Keep old routes usable, but choose one search result per language."""
    if path in {"", "en/"}:
        return ""
    return path if path.startswith(("en/", "zh/")) else "en/" + path


def canonical_url(url: str) -> str:
    if not url.startswith(SITE_URL):
        return url
    return SITE_URL + canonical_path(url.removeprefix(SITE_URL))


def seo_head(
    canonical: str,
    description: str,
    site_config: dict[str, Any],
    *,
    title: str = "Summa",
    asset_prefix: str = "",
    og_type: str = "website",
    image_alt: str = "Summa research training opportunity directory",
    alternates: dict[str, str] | None = None,
    indexable: bool = True,
) -> str:
    """Canonical link, Open Graph, Twitter card, and verification tags."""
    asset_prefix = "../" if asset_prefix == "../" else ""
    seo = site_config.get("seo", {}) if isinstance(site_config.get("seo"), dict) else {}
    verification = str(seo.get("google_site_verification", "")).strip()
    return render_template(
        "components/seo_head.html",
        canonical=canonical_url(canonical),
        description=description,
        title=title,
        asset_prefix=asset_prefix,
        og_image=OG_IMAGE,
        og_type=og_type,
        image_alt=image_alt,
        alternates={lang: canonical_url(url) for lang, url in (alternates or {}).items()},
        verification=verification,
        indexable=indexable,
    )


def favicon_svg() -> str:
    return read_static_asset("favicon.svg")


SEO_LOCATION_STOPWORDS = (
    "virtual",
    "online",
    "webinar",
    "multiple",
    "preview",
    "schedule",
    "various",
    "tbd",
    "uncertain",
)


def seo_location_ok(location: str) -> bool:
    value = location.strip().lower()
    if not value or len(value) > 70:
        return False
    return not any(word in value for word in SEO_LOCATION_STOPWORDS)


def jsonld_block(
    candidates: list[Candidate],
    *,
    public_location: Callable[[str], str],
    website: bool = True,
) -> str:
    """Homepage WebSite and ItemList markup.

    Event markup belongs on each event's leaf page. The homepage is only a
    crawlable directory whose items point to Summa's canonical detail URLs.
    """
    graph: list[dict[str, Any]] = [
        {
            "@context": "https://schema.org",
            "@type": "WebSite",
            "name": "Summa",
            "url": SITE_URL,
            "inLanguage": "en",
            "description": SITE_DESCRIPTION,
        }
    ] if website else []
    elements = []
    position = 1
    for candidate in candidates:
        location = public_location(candidate.location).strip()
        item: dict[str, Any] = {
            "@type": "ListItem",
            "position": position,
            "url": SITE_URL + candidate_detail_href(candidate),
            "name": candidate.title,
        }
        if location and seo_location_ok(location):
            item["description"] = f"{candidate.organizer} · {location}"
        elements.append(item)
        position += 1
    if elements:
        graph.append(
            {
                "@context": "https://schema.org",
                "@type": "ItemList",
                "name": "Open research school opportunities",
                "itemListElement": elements,
            }
        )
    if not graph:
        return ""
    payload = json.dumps(graph, ensure_ascii=False, indent=2)
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return render_template("components/jsonld.html", payload=payload)


def event_metadata(relative: str, source_url: str, mode: str) -> dict[str, str]:
    """Use the same evidence for live and retained edition pages."""
    canonical = canonical_url(SITE_URL + relative)
    fields = {"url": canonical, "mainEntityOfPage": canonical}
    if official := safe_external_url(source_url):
        fields["sameAs"] = official
    attendance = {"in-person": "OfflineEventAttendanceMode", "hybrid": "MixedEventAttendanceMode"}
    if mode in attendance:
        fields["eventAttendanceMode"] = "https://schema.org/" + attendance[mode]
    return fields


def event_jsonld_block(
    candidate: Candidate,
    *,
    public_location: Callable[[str], str],
) -> str:
    """EducationEvent markup for one canonical detail page."""
    if (candidate.is_online_only or candidate.flexible_research_dates
            or not candidate.start_date or not candidate.end_date or candidate.start_date > candidate.end_date):
        return ""
    location = public_location(candidate.location).strip()
    if not seo_location_ok(location):
        return ""
    description = seo_description(
        candidate.summary
        or candidate.recommendation_reason
        or f"Research training programme organized by {candidate.organizer}."
    )
    event: dict[str, Any] = {
        "@context": "https://schema.org",
        "@type": "EducationEvent",
        "name": candidate.title,
        **event_metadata(candidate_detail_href(candidate), candidate.source_url, candidate.mode),
        "startDate": candidate.start_date.isoformat(),
        "endDate": candidate.end_date.isoformat(),
        "location": {"@type": "Place", "name": location},
        "description": description,
        "image": [OG_IMAGE],
    }
    if candidate.organizer and candidate.organizer.lower() != "uncertain":
        event["organizer"] = {"@type": "Organization", "name": candidate.organizer}
    # Admissions deadlines do not establish event status or public ticket availability.
    # Keep fees in the visible financial summary: fee_eur can be a conversion or a
    # registration-only waiver, and application_link may require competitive selection.
    if candidate.sessions:
        event["subEvent"] = [
            {
                "@type": "EducationEvent",
                "name": f"{candidate.title} — {session.name}",
                "startDate": session.start_date.isoformat(),
                "endDate": session.end_date.isoformat(),
                "location": {"@type": "Place", "name": location},
            }
            for session in candidate.sessions
        ]
    payload = json.dumps(event, ensure_ascii=False, indent=2)
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return render_template("components/jsonld.html", payload=payload)


def seo_description(value: str, *, max_length: int = 160) -> str:
    """Normalize extracted prose into a compact, stable search snippet."""
    text = " ".join(value.split()).strip()
    if len(text) <= max_length:
        return text
    return text[: max_length - 1].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"


def watermark() -> str:
    """Visible and HTML-comment attribution.

    The visible line is intentionally tiny but present. If a third-party mirrors
    the tables without attribution, the hidden canary string surfaces them.
    """
    return render_template("components/watermark.html", site_url=SITE_URL, canary=CANARY)
