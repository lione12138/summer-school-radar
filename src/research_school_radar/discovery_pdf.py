"""Use a small labelled PDF notice as evidence for one dated HTML discovery call."""
from __future__ import annotations

from dataclasses import replace
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from .date_extraction import _all_deadlines, _date_ranges
from .discovery_input import public_fetch_url
from .edition_links import _YEAR, _edition, _links, _teaching_dates_agree, _unambiguous, _usable, _words
from .evidence import record_origin
from .linked_costs import cost_fields
from .linked_fields import APPLICATION_ROUTE, _conflict, missing_roles, supplement
from .models import Candidate, Page, Source
from .pdf_evidence import fetch_pdf_pages
from .programme_scope import PROGRAMME_RE
from .utils import clean_space


_NOTICE = (
    r"(?:call for applications|application (?:details|guidelines|instructions|information|brochure)|"
    r"(?:school|program(?:me)?) (?:information|brochure)|brochure)"
)
_LABEL = re.compile(rf"(?:download )?(?:the )?{_NOTICE}(?: pdf)?")
# Accept only independently labelled blocks. A line wrap is not a new field
# unless the following line starts with one of these labels.
_BLOCK = re.compile(
    r"(?m)(?:^|(?<=[.!]) )(?P<label>"
    r"(?P<duration>(?:course|school|program(?:me)?|teaching|training|event) dates)|"
    r"(?P<deadline>(?:application|registration) deadline|applications close|apply by)|"
    r"(?P<fees>(?:registration|participation|course|tuition|program(?:me)?) fees?)|"
    r"(?P<funding>funding|financial support)|(?P<eligibility>eligibility(?: criteria)?))\s*:\s*", re.I,
)
_UNRELATED = re.compile(
    r"\b(?:tracks?|sessions?|cohorts?|agenda|webinars?|workshops?|conferences?|early[- ]bird|"
    r"payment deadline|tentative|previous|draft|cancelled|canceled|postponed|rescheduled|"
    r"applications? (?:are |is )?closed|online[- ]only|fully online|virtual|hybrid)\b", re.I,
)


def pdf_target(parent: Page) -> str:
    """Never follow arbitrary PDF search hits, hidden links or a second link hop."""
    if (parent.source.layer != "discovery" or parent.stale_if_error or ".pdf" not in parent.html.lower()
            or not _usable(parent.url) or parent.url.rstrip("/") != parent.source.url.rstrip("/")
            or not _edition(parent.title, parent.url) or not _unambiguous(parent)):
        return ""
    name, visible = _words(parent.title), _words(parent.text)
    year = _YEAR.search(name)[0]
    soup = BeautifulSoup(parent.html, "html.parser")
    for tag in soup.select("nav, aside, del, s, [hidden], [aria-hidden=true]"):
        tag.decompose()
    for tag in soup.find_all(style=re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)):
        tag.decompose()
    choices = set()
    for url, label in _links(replace(parent, html=str(soup))):
        if not url.lower().endswith(".pdf") or label not in visible:
            continue
        if not _LABEL.fullmatch(label.removeprefix(name + " ").removesuffix(" " + name)):
            continue
        path = _words(urlsplit(url).path)
        if _UNRELATED.search(path) or any(y != year for y in _YEAR.findall(path)):
            continue
        choices.add(url)
    return next(iter(choices)) if len(choices) == 1 else ""


def fetch_pdf_notice(parent: Page, url: str) -> list[Page]:
    """One public, exact-host request. Keep each physical page independently citable."""
    if not url or url != pdf_target(parent):
        raise ValueError("Not the unique linked discovery notice")
    public_fetch_url(url)
    texts = fetch_pdf_pages(url, allowed_hosts=frozenset({urlsplit(parent.url).hostname}))
    source = Source("Discovery: linked PDF", url, "discovery", parent.source.region, "pdf_evidence")
    return [Page(f"{url}#page={i}", parent.title, "\n".join(clean_space(s) for s in text.splitlines() if s.strip()),
                 "", source, parent.fetched_at)
            for i, text in enumerate(texts, 1)]


def _sections(parent: Page, pages: list[Page], year: int) -> dict[str, Page]:
    """Require the exact edition on page one and reject a conflicting page anywhere."""
    url = pdf_target(parent)
    if not url:
        return {}
    heading = re.compile(rf"^(?:{_NOTICE}[\s.:–—-]+)?{re.escape(parent.title)}(?=[\s.:–—-]|$)", re.I)
    blocks = {}
    for i, page in enumerate(pages, 1):
        if (page.url != f"{url}#page={i}" or page.source.url != url or page.source.layer != "discovery"
                or page.stale_if_error or not page.text or page.html):
            return {}
        text, named = heading.subn("", page.text, count=1)
        text = text.lstrip(" .:–—-\n")
        text = re.sub(rf"^{_NOTICE}(?=[\s.:–—-]|$)[\s.:–—-]*", "", text, count=1, flags=re.I)
        if (i == 1 and not named or PROGRAMME_RE.search(text) or _UNRELATED.search(text)):
            return {}
        matches = list(_BLOCK.finditer(text))
        if not matches and named and not text:
            continue
        if not matches or matches[0].start() != 0:
            return {}
        for index, match in enumerate(matches):
            key = next(k for k, v in match.groupdict().items() if k != "label" and v)
            end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
            section = clean_space(text[match.start("label"):end])
            if (key in blocks or len(section) > 600 or not clean_space(text[match.end():end])
                    or key != "deadline" and any(y != str(year) for y in _YEAR.findall(section))):
                return {}
            blocks[key] = replace(page, text=section)
    return blocks


def supplement_pdf(row: Candidate, parent: Page, pages: list[Page], allowed: set[str],
                   profile: dict) -> tuple[Candidate, list[str]]:
    """Read each notice atomically through the same gates as linked HTML."""
    if (row.source_layer != "discovery" or row.source_url.rstrip("/") != parent.url.rstrip("/")
            or _words(row.title) != _words(parent.title) or row.source_conflicts or row.sessions
            or row.flexible_research_dates or row.is_online_only or not _edition(parent.title, parent.url)):
        return row, []
    year = int(_YEAR.search(_words(parent.title))[0])
    blocks = _sections(parent, pages, year)
    if not blocks:
        return row, []
    allowed = allowed & missing_roles(row)
    dates = []
    for key, part in blocks.items():
        text = part.text
        if key == "duration":
            ranges = _date_ranges(text)
            if len(ranges) != 1 or text.partition(":")[2].strip().rstrip(".") != ranges[0][2]:
                return row, []
            first, last, quote = ranges[0]
            if (row.start_date and first != row.start_date or row.end_date and last != row.end_date):
                return _conflict(row, part, quote), []
            dates.insert(0, text)
        elif key == "deadline":
            deadlines = _all_deadlines(text)
            if len(deadlines) != 1 or text.rstrip(".") != deadlines[0][1].rstrip("."):
                return row, []
            cutoff, quote = deadlines[0]
            if row.deadline and cutoff != row.deadline:
                return _conflict(row, part, quote), []
            dates.append(text)
        elif _date_ranges(text) or _all_deadlines(text):
            return row, []
        elif key in {"fees", "funding"}:
            terms = cost_fields(text, key, profile)
            if not terms:
                return row, []
            field = "fee_eur" if key == "fees" else "funding_available"
            existing = getattr(row, field)
            if existing is not None and existing != terms[field]:
                return _conflict(row, part, text), []

    updated, fields = row, []
    if "dates" in allowed:
        if (not dates or not APPLICATION_ROUTE.search(parent.text)
                or row.application_link.rstrip("/") != parent.url.rstrip("/")):
            return row, []
        # Pass both labels together solely for temporal validation. Rebind
        # every accepted field to its actual page before handing off to audit.
        schedule = replace(blocks.get("duration") or blocks["deadline"], text=" ".join(dates))
        updated, fields = supplement(row, parent, schedule, "dates", allowed, profile, year)
        if updated.source_conflicts or not fields:
            return updated, []
        for key in fields:
            source = blocks[key]
            if updated.evidence_excerpts[key] not in source.text:
                return row, []
            record_origin(updated, key, source.url)
            if key == "duration":
                for date_field in ("start_date", "end_date"):
                    record_origin(updated, date_field, source.url)
    for key in ("fees", "funding", "eligibility"):
        if key in blocks and key in allowed:
            updated, added = supplement(updated, parent, blocks[key], key, allowed, profile, year)
            if updated.source_conflicts:
                return updated, []
            if not added:
                return row, []
            fields.extend(added)
    if fields and not _teaching_dates_agree(parent, updated.start_date, updated.end_date):
        return row, []
    return updated, fields
