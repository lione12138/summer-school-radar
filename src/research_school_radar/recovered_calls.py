"""Associate an already fetched application page with its referring announcement."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
import re
from urllib.parse import urlsplit

from .date_extraction import _all_deadlines
from .edition_links import _edition, _unambiguous, _usable, visible_programme_html
from .evidence import APPLICATION_ACTION, record_origin
from .linked_application import _same_dates
from .models import Candidate, Page
from .run_date import current_date
from .utils import clean_space


def _referral(parent: Page, portal: Page) -> str:
    # An identical headline on a third-party mirror is insufficient. Require
    # one visible referral and a common contact on the publisher's domain.
    host = urlsplit(parent.url).hostname.removeprefix("www.")
    contact = re.compile(rf"(?<![\w.+-])[\w.+-]+@{re.escape(host)}(?![\w-]|\.\w)")
    soup = visible_programme_html(parent)
    target = clean_space(visible_programme_html(portal).get_text(" "))
    contacts = set(contact.findall(parent.text.casefold())).intersection(contact.findall(portal.text.casefold()))
    if (not contacts.intersection(contact.findall(soup.get_text(" ").casefold()), contact.findall(target.casefold()))
            or APPLICATION_ACTION.findall(target) != APPLICATION_ACTION.findall(portal.text)):
        return ""
    notices = []
    for anchor in soup.select("p a[href]"):
        paragraph = anchor.find_parent("p")
        quote = clean_space(paragraph.get_text(" "))
        if (quote in parent.text and len(quote) <= 360 and re.search(r"\bapplication\b", quote, re.I)
                and re.search(r"\bregistration\b", quote, re.I)):
            notices.append((anchor["href"], quote))
    return notices[0][1] if len(notices) == 1 and notices[0][0] == portal.url else ""


def _same_call(row: Candidate, page: Page) -> bool:
    if (page.stale_if_error or page.catalogue_links or page.source.layer != "discovery"
            or row.source_layer != "discovery" or row.identity_key or row.sessions or row.source_conflicts
            or row.evidence_excerpts or row.evidence_sources or row.title != page.title
            or not (page.source.url == page.url == row.source_url == row.application_link)
            or not _usable(page.url) or not _edition(row.title, page.url) or not page.text.startswith(row.title)
            or not row.start_date or not row.end_date or not row.deadline or row.deadline_status != "open"
            or not current_date() <= row.deadline <= row.start_date <= row.end_date
            or (row.application_opens and row.application_opens > current_date())
            or str(row.start_date.year) not in row.title):
        return False
    return (all(q and q in page.text for q in (row.deadline_evidence, row.duration_evidence, row.fee_evidence))
            and _same_dates(page, row, optional=True) and _unambiguous(page, confirmed_heading=row.title)
            and {d for d, _ in _all_deadlines(page.text, row.start_date)} == {row.deadline})


def _connect(row: Candidate, parent: Page, child: Candidate, portal: Page) -> Candidate | None:
    if (row.title != child.title or not row.organizer or row.organizer not in parent.text
            or not _same_call(row, parent) or not _same_call(child, portal)
            or not (notice := _referral(parent, portal))):
        return None
    actions = APPLICATION_ACTION.findall(portal.text)
    if len(actions) != 1:
        return None
    for field in ("start_date", "end_date", "deadline", "duration_days", "fee", "fee_eur", "fee_evidence",
                  "eligibility", "funding_evidence"):
        if getattr(row, field) != getattr(child, field):
            return None
    if (row.mode not in ("uncertain", "in-person") or child.mode != "in-person"
            or (child.location and child.location != row.location)
            or (child.organizer and child.organizer != row.organizer)):
        return None
    # No fields are inferred from the destination. Independently extracted
    # terms stay on the primary and the application claim must cite the portal.
    result = deepcopy(row)
    result.application_link = portal.url
    result.discovery_verified = False
    for key, doc, quote in (
        ("deadline", parent, row.deadline_evidence), ("duration", parent, row.duration_evidence),
        ("fee", parent, row.fee_evidence), ("application_notice", parent, notice),
        ("application_overview", portal, portal.title), ("application_link", portal, actions[0]),
    ):
        record_origin(result, key, doc.url)
        result.evidence_excerpts[key] = quote
    return result


def connect_recovered_calls(candidates: list[Candidate], recovered: list[Candidate], pages: list[Page]) -> list[Candidate]:
    """Collapse only unambiguous pairs. Keep unrelated recovery inputs untouched."""
    docs = {p.url: p for p in pages if p.source.layer == "discovery"}
    parents = {c.source_url: c for c in candidates if c.source_layer == "discovery"}
    counts = Counter(c.source_url for c in [*candidates, *recovered])
    replacements = {}
    remaining = []
    for child in recovered:
        portal = docs.get(child.source_url)
        lead = portal.source.notes[6:] if portal and portal.source.notes.startswith("Lead: ") else ""
        if (lead in parents and lead in docs and counts[lead] == counts[child.source_url] == 1
                and (pair := _connect(parents[lead], docs[lead], child, portal))):
            replacements[lead] = pair
        else:
            remaining.append(child)
    return [replacements.get(c.source_url, c) for c in candidates] + remaining
