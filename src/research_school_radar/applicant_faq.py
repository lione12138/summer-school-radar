"""Pair an explicit FAQ invitation with its registered call before record audit."""
from __future__ import annotations

from dataclasses import replace
from urllib.parse import urlsplit
import re

from .applicant_evidence import SCOPE, _links_to, _text
from .application_access import access_flags
from .application_routes import WORLDWIDE_FAQ
from .date_extraction import _all_deadlines, _date_ranges
from .edition_links import _usable, visible_programme_html
from .evidence import document_key, document_owners
from .models import Candidate, Page


_LIMIT = re.compile(
    r"\b(?:nationality|citizenship|passport|permanent resident|only (?:open|available) to|"
    r"not eligible if|restricted to|must (?:live|reside|study) in|except for students from|"
    r"(?:applications?|students) from .{1,50}(?:cannot|may not|ineligible))\b", re.I,
)


def _invitation(row: Candidate, root: Page, faq: Page) -> str:
    if (not row.deadline or not row.start_date or not row.end_date
            or not root.fetched_at == faq.fetched_at <= row.deadline < row.start_date <= row.end_date
            or any(p.stale_if_error or not p.html or p.source.layer != "1" or not p.source.enabled
                   or p.url != p.source.url or not _usable(p.url) or p.source.source_id != row.registry_id
                   or p.source.programme_key not in ('', row.programme_key)
                   for p in (root, faq))
            or urlsplit(root.url).netloc != urlsplit(faq.url).netloc
            or not _usable(row.application_link)
            or not row.deadline_evidence or not row.duration_evidence
            or _date_ranges(row.duration_evidence) != [(row.start_date, row.end_date, row.duration_evidence)]
            or _all_deadlines(row.deadline_evidence, row.start_date) != [(row.deadline, row.deadline_evidence)]):
        return ""
    main, doc = (visible_programme_html(p, keep_navigation=True) for p in (root, faq))
    if (_text(main).count(row.duration_evidence) != 1
            or not _links_to(main, root.url, faq.url) or not _links_to(doc, faq.url, root.url)):
        return ""
    for page, tree in ((root, main), (faq, doc)):
        text = _text(tree)
        if (text.count(row.deadline_evidence) != 1 or _LIMIT.search(text)
                or not _links_to(tree, page.url, row.application_link)):
            return ""
    matches = list(WORLDWIDE_FAQ.finditer(_text(doc)))
    if len(matches) != 1 or faq.text.count(matches[0][0]) != 1:
        return ""
    quote = matches[0][0]
    for heading in doc.select("h2, h3, h4, h5, h6"):
        if not quote.startswith(_text(heading) + " ") or heading.find_parent(["nav", "header", "aside", "form"]):
            continue
        answer = heading.find_next_sibling()
        if not answer or answer.name != "p" or _text(heading) + " " + _text(answer) != quote:
            continue
        following = answer.find_next_sibling()
        if following and following.name == heading.name and _text(following).endswith("?"):
            return quote
    return ""


def retain_registered_faq(rows: list[Candidate], pages: list[Page]) -> None:
    """Never use an FAQ to create a candidate or change a scanner record."""
    roots = {p.url: p.source.evidence_urls["applicant_faq"] for p in pages
             if p.source.evidence_urls.get("applicant_faq") and p.url == p.source.source_id}
    if not roots:
        return
    owners = document_owners(rows)
    for index, row in enumerate(rows):
        target = roots.get(row.source_url)
        if (not target or target == row.source_url or row.source_layer != "1" or not row.programme_key
                or row.registry_id != row.source_url or row.sessions or row.source_conflicts
                or row.deadline_status != "open" or SCOPE in row.evidence_excerpts or not row.eligibility
                or access_flags(row.eligibility) or _LIMIT.search(row.eligibility)):
            continue
        if (owners.get((False, document_key(row.source_url))) is not row
                or (False, document_key(target)) in owners):
            continue
        parents = [p for p in pages if p.url == row.source_url]
        children = [(i, p) for i, p in enumerate(pages) if p.url == target]
        if len(parents) != 1 or len(children) != 1:
            continue
        page_index, faq = children[0]
        if quote := _invitation(row, parents[0], faq):
            # A registered source may get its stable programme key from a
            # reviewed edition. Bind only this unique audit copy after checking
            # both page links, deadline, application destination and owner.
            pages[page_index] = replace(faq, source=replace(faq.source, programme_key=row.programme_key))
            rows[index] = replace(row, evidence_sources={**row.evidence_sources, SCOPE: target},
                                  evidence_excerpts={**row.evidence_excerpts, SCOPE: quote})
