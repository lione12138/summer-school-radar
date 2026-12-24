"""Keep discovery inputs anchored to the fetched announcement, not the search result."""
from __future__ import annotations

from dataclasses import replace
import re

from bs4 import BeautifulSoup

from .models import Page
from .programme_scope import PROGRAMME_RE
from .utils import clean_space


_BOILERPLATE = """
    script, style, noscript, template, svg, nav, [role=navigation], [role=banner],
    .breadcrumbs, .breadcrumb, .related-events, .related-posts, .related-news, .other-news,
    .site-header, .site-footer, .footer-banner, .privacy-layer-container, .cookie-banner,
    .dpir-region__secondary, .dpir-news-share, .person-carousel, #marginal-section
"""
_ORGANIZER = re.compile(
    r"(?i:\b(?:organi[sz]ed by|hosted by|organi[sz]ers?\s*:)\s+(?:the )?)"
    r"(?P<name>[A-ZÀ-ÖØ-Þ][\w&'’-]*(?: (?:[A-ZÀ-ÖØ-Þ][\w&'’-]*|of|for|the|and|&|in)){0,13})"
    r"(?=[.,;:(]|\s+(?:will|with|within|on|from|at|in|to)\b|$)"
)
_ATTENDANCE_OPTIONS = re.compile(
    r"(?i:\b(?:in[- ]person|on[- ]?site))"
    r"(?:\s+(?:in|at)\s+(?P<place>[A-ZÀ-ÖØ-Þ][\w'’\-]*(?: [A-ZÀ-ÖØ-Þ][\w'’\-]*){0,4}))?"
    r"\s+(?:and|or)\s+online(?=$|[\s]*[.,;:)]|\s+(?:via|using|through|on Zoom)\b)"
    r"|(?i:\bonline\s+(?:and|or)\s+(?:in[- ]person|on[- ]?site)\b)"
)
_VENUE_BEFORE_LINK = re.compile(
    r"\b(?:Venue|Location):\s*([^.;]{3,92}?)\s+(?:Call for Applications|Application Form|Apply Now)\b", re.I
)
_AUDIENCE = re.compile(
    r"\binvites? applications from ((?:postgraduate|graduate|doctoral|undergraduate|PhD) students[^.;]{0,200})(?=[.;])",
    re.I,
)


def _organizer(text: str) -> str:
    """A publisher, venue, or search headline is not an organizer claim."""
    for match in _ORGANIZER.finditer(text):
        name = match.group("name").rstrip(".")
        if re.search(r"\b(?:University|Institute|School|Department|Centre|Center|Academy|Association|College)\b", name):
            return name
    return ""


def _isolated_call(root):
    """Keep a single named training call separate from sibling research programmes."""
    panels = []
    for panel in root.select('details, [role=tabpanel], .accordion-item, [class$="accordion"]'):
        heading = panel.find(["summary", "h1", "h2", "h3", "h4"])
        title = clean_space(heading.get_text(" ")) if heading else ""
        if re.search(r"\b(?:program(?:me)?|school|course)\b", title, re.I):
            panels.append((panel, title))
    if len(panels) < 2:
        return None
    matches = [(panel, title) for panel, title in panels if PROGRAMME_RE.search(title)]
    if not matches:
        return None
    if len(matches) > 1:
        # A search result cannot decide which of several calls owns the URL.
        return "", "", ""
    panel, title = matches[0]
    title = re.sub(r"\s*\[applications?\s+open\]\s*$", "", title, flags=re.I)
    return title, clean_space(panel.get_text(" ")), str(panel)


def prepare_discovery_page(page: Page) -> Page:
    """Use only the fetched call and its markup. Never use search snippets."""
    if page.source.layer != "discovery":
        return page
    soup = BeautifulSoup(page.html, "html.parser")
    title = clean_space(soup.title.get_text(" ")) if soup.title else ""
    for node in soup.select(_BOILERPLATE):
        node.decompose()
    main = soup.select_one("main, [role=main]") or soup.body or soup
    if main is soup.body or main is soup:
        for node in main.select("body > header, body > footer, head"):
            node.decompose()
    heading = main.find("h1")
    heading_text = clean_space(heading.get_text(" ")) if heading else ""
    # A news article can share a page with several other announcements. Avoid
    # treating an arbitrary first card on a multi-article listing as the call.
    article = heading.find_parent("article") if heading else None
    root = article or main.select_one("#content-section, [itemprop=articleBody]") or main
    isolated = _isolated_call(root)
    if isolated:
        # Limit structured dates, application URLs and later audit evidence too.
        title, content, html = isolated
    else:
        title, html = heading_text or title, page.html
        content = clean_space(root.get_text(" "))
        if heading_text and heading_text not in content:
            content = clean_space(f"{heading_text} {content}")
    source = replace(page.source, name=_organizer(content), region="")
    return replace(page, source=source, title=title, text=content, html=html)


def discovery_overrides(page: Page) -> dict[str, str]:
    """Derive structured fields separately so evidence remains verbatim."""
    if page.source.layer != "discovery":
        return {}
    from .fee_extraction import country_tier_fee
    result = {"organizer": _organizer(page.text), "topic_text": page.text}
    result.update(country_tier_fee(page.text))
    venue = _VENUE_BEFORE_LINK.search(page.text)
    if venue:
        result["location"] = venue.group(1)
    audience = _AUDIENCE.search(page.text)
    if audience:
        result["eligibility"] = audience.group(1)
    venue_date = re.search(
        r"\b(?:[Ss]chool|[Cc]ourse|[Pp]rogramme)(?: 20\d\d)? will take place on \d{1,2}[-–]\d{1,2} [A-Z][a-z]+ 20\d\d "
        r"in ([A-ZÀ-ÖØ-Þ][\w'’-]*(?: [A-ZÀ-ÖØ-Þ][\w'’-]*){0,3}, [A-ZÀ-ÖØ-Þ][\w'’-]*(?: [A-ZÀ-ÖØ-Þ][\w'’-]*){0,3})[.]",
        page.text,
    )
    if (venue_date and re.search(r"\b(?:own travel and accommodation|travel to the venue)\b", page.text, re.I)
            and not re.search(r"\b(?:fully online|online[- ]only|online exclusively|hybrid|virtual event)\b", page.text, re.I)):
        result.update(mode="in-person", mode_evidence=venue_date[0], location=venue_date[1])
    match = _ATTENDANCE_OPTIONS.search(page.text)
    if match and not re.search(r"\b(?:fully online|online[- ]only|online exclusively)\b", page.text, re.I):
        result["mode"] = "hybrid"
        result["mode_evidence"] = match.group()
        if match.group("place"):
            result.setdefault("location", match.group("place"))
    return result
