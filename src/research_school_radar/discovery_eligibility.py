"""Recover literal applicant information on a single discovery call before its normal audit."""
from __future__ import annotations

from dataclasses import replace
import re

from .application_access import access_flags
from .application_routes import INTERNATIONAL_NOTICE
from .edition_links import _usable, visible_programme_html
from .evidence import document_key, document_owners, is_discovery_track
from .models import Candidate, Page
from .utils import clean_space


_HEADING = re.compile(r"Who can apply(?: and what does the application include)?\?|Eligibility", re.I)
_WORDS = re.compile(r"\b(?:except\w*|unless|previously|last year|not eligible|no longer|only open to|"
                    r"citizenship|residency|visa|invitation letters?|international participants?)\b", re.I)


def _quote(c: Candidate, page: Page) -> str:
    if (page.stale_if_error or not page.html or page.source.url != page.url
            or page.catalogue_links or not page.source.enabled or not _usable(page.url)
            or c.application_link != page.url or not c.deadline or page.fetched_at > c.deadline
            or not c.start_date or not c.end_date or not c.deadline < c.start_date <= c.end_date
            or c.deadline_status != "open" or c.source_conflicts or c.sessions
            or c.duration_days != 1 + (c.end_date - c.start_date).days
            or c.evidence_excerpts or c.discovery_verified or is_discovery_track(c)
            or not c.duration_evidence or not c.deadline_evidence or str(c.start_date.year) not in c.title
            or c.evidence_sources.get("eligibility", page.url) != page.url):
        return ""
    # Preserve a literal paragraph when the extractor already found the full
    # eligibility text but not its citation. Never turn a summary into a quote.
    existing = c.eligibility.strip()
    if existing:
        if not access_flags(existing) or page.text.count(existing) != 1:
            return ""
    elif c.eligibility_zh or not INTERNATIONAL_NOTICE.search(page.text):
        return ""
    doc = visible_programme_html(page)
    for node in doc.select("aside, form, nav, footer, template"):
        node.decompose()
    # A local <header> may wrap the "Who can apply" heading. Exclude the
    # site masthead and repeated responsive banners from the date count.
    for header in doc.select("header"):
        if not _HEADING.fullmatch(clean_space(header.get_text(" "))):
            header.decompose()
    text = clean_space(doc.get_text(" "))
    if (c.title not in text or text.count(c.deadline_evidence) != 1
            or re.sub("[–—]", "-", text).count(re.sub("[–—]", "-", c.duration_evidence)) != 1):
        return ""
    if existing:
        blocks = [p for p in doc.select("p") if clean_space(p.get_text(" ")) == existing]
        if len(blocks) != 1 or not 30 <= len(existing) <= 900:
            return ""
        heading = blocks[0].find_previous(["h1", "h2", "h3", "h4"])
        following = text.split(existing, 1)[-1].partition(c.deadline_evidence)[0]
        if (heading and _HEADING.fullmatch(clean_space(heading.get_text(" ")))
                and not blocks[0].find_parent("header") and existing in text.partition(c.deadline_evidence)[0]
                and not _WORDS.search(following)
                and not re.search(r"\b(?:only|exclud\w*|limited to|ineligible|must (?:live|reside))\b",
                                  following, re.I)):
            return existing
        return ""
    # A positive invitation and a refusal of visa assistance are one fact.
    hits = [m[0] for m in INTERNATIONAL_NOTICE.finditer(text)]
    if len(hits) != 1 or page.text.count(hits[0]) != 1:
        return ""
    quote, = hits
    before, _, after = text.partition(quote)
    period = before.rpartition(c.deadline_evidence)[2]
    if (not after.startswith(" DETAILS ") or c.duration_evidence not in period or len(period) > 420
            or _WORDS.search(before + after) or set(re.findall(r"\b20\d\d\b", period)) != {str(c.start_date.year)}):
        return ""
    blocks = [n for n in doc.select("div, p") if clean_space(n.get_text(" ")) == quote]
    return quote if len(blocks) == 1 and not blocks[0].find_parent("header") else ""


def retain_discovery_eligibility(rows: list[Candidate], pages: list[Page]) -> None:
    """Replace only unattested display copies. Shared pages cannot own a general invitation."""
    found: dict[str, Page | None] = {}
    for page in pages:
        if page.source.layer == "discovery":
            found[page.url] = page if page.url not in found else None
    if not found:
        return
    owners = document_owners(rows)
    for index, row in enumerate(rows):
        if row.source_layer != "discovery" or owners.get((True, document_key(row.source_url))) is not row:
            continue
        page = found.get(row.source_url)
        if page and (quote := _quote(row, page)):
            rows[index] = replace(
                row, eligibility=quote,
                evidence_excerpts={**row.evidence_excerpts, "eligibility": quote},
                evidence_sources={**row.evidence_sources, "eligibility": page.url},
            )
