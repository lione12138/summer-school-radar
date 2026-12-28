"""Bounded official ICTS school discovery, excluding admissions and meetings."""
from dataclasses import replace
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .collect import fetch_source
from .date_extraction import _all_deadlines, _date_ranges
from .edition_links import visible_programme_html
from .extract import _extract_candidate, extract_candidate
from .models import Source
from .parse import is_excluded_programme
from .programme_scope import is_summer_research
from .utils import clean_space

ICTS_URL = "https://www.icts.res.in/programs/upcoming"
_DETAIL = re.compile(r"https://(?:www\.)?icts\.res\.in/program/[a-zA-Z0-9_-]+")
_MIXED = re.compile(
    r"\bschool (?:and|&|followed by) (?:an? )?(?:research )?(?:workshop|conference)\b|"
    r"\b(?:second week|week (?:two|2))\b[^.]{0,100}\b(?:workshop|conference|talks on recent research)\b", re.I,
)


def school_links(page):
    soup = BeautifulSoup(page.html, "html.parser")
    cards = soup.select(".event-title a[href]")
    if not cards:
        raise ValueError("ICTS programme catalogue structure missing")
    links = []
    for anchor in cards:
        url = urljoin(page.url, anchor["href"])
        if (re.search(r"\bschool\b", anchor.get_text(" ", strip=True), re.I)
                and url.startswith("https://www.") and _DETAIL.fullmatch(url)):
            if url not in links:
                links.append(url)
    return links[:20]


def _advanced_school(page, profile):
    """Confirm the course label without adding words to any source evidence."""
    text = page.text
    if (page.stale_if_error or not re.search(r"\bAdvanced School\b", page.title, re.I)
            or is_summer_research(text) or is_excluded_programme(text)
            or re.search(r"\b(?:conference|workshop|online|virtual|hybrid)\b", text, re.I)
            or not re.search(r"\b(?:lectures|tutorials|mini-courses)\b", text, re.I)
            or len(periods := _date_ranges(text)) != 1):
        return None
    start, _, span = periods[0]
    deadlines = _all_deadlines(text, start)
    venue = re.search(r"\bVENUE ([A-Za-z -]{1,65}(?:Hall|Auditorium), ICTS,? Bengaluru)\b", text)
    if (not venue or f"DATE & TIME {span} {venue[0]}" not in text or len(deadlines) != 1
            or deadlines[0][0] > start or not deadlines[0][1].startswith("APPLICATION DEADLINE")):
        return None
    fields = dict(programme_confirmed=True, title=page.title, location=venue[1], mode_evidence=venue[0])
    return _extract_candidate(page, profile, verified_intake=False, research_fields=fields)


def school_candidate(page, profile):
    if not _DETAIL.fullmatch(page.url):
        raise ValueError("ICTS programme URL mismatch")
    articles = visible_programme_html(page).select("article.programs")
    if len(articles) != 1:
        raise ValueError("ICTS programme body missing")
    # The site-wide menu includes PhD admissions; only this programme is evidence.
    body, = articles
    text = clean_space(body.get_text(" "))
    title, label, _ = text.partition(" ORGANIZERS ")
    if not label or not re.search(r"\bschool\b", title, re.I):
        raise ValueError("ICTS detail is not a school")
    if _MIXED.search(text):
        raise ValueError("ICTS school requires dates separate from the subsequent event")
    scoped = replace(page, title=title, html=str(body), text=text)
    skips = {}
    candidate = extract_candidate(scoped, profile, skips=skips)
    if candidate is None and skips.get(page.source.name) == ["programme_type_unconfirmed"]:
        candidate = _advanced_school(scoped, profile)
    if candidate is None or candidate.start_date is None or candidate.end_date is None:
        raise ValueError("ICTS school dates not extracted")
    candidate.identity_key = f"icts:{urlparse(page.url).path}:{candidate.start_date.isoformat()}"
    candidate.organizer = "International Centre for Theoretical Sciences (ICTS-TIFR)"
    support = re.search(r"There may be limited travel support for participants from India\.", text)
    if support:
        candidate.funding_available = True
        candidate.funding_type = ["travel grant"]
        candidate.funding_evidence = support[0]
        candidate.funding_scope = support[0]
    return candidate


def icts_schools(profile, http_cache=None):
    source = Source("ICTS Schools", ICTS_URL, "1", "South Asia", "research_institute")
    listing = fetch_source(source, http_cache=http_cache)
    candidates, errors = [], []
    for url in school_links(listing):
        try:
            page = fetch_source(replace(source, url=url), http_cache=http_cache)
            candidates.append(school_candidate(page, profile))
        except Exception as exc:
            errors.append(f"ICTS {url}: {exc}")
    return candidates, errors
