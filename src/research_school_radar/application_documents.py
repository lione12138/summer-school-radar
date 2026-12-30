"""Attach short application instructions to an already extracted, dated edition."""
from __future__ import annotations

import calendar
from dataclasses import replace
from datetime import date
import re
from urllib.parse import urlsplit

from .application_material_notes import dated_notes
from .application_materials import _ITEM, application_materials
from .date_extraction import _all_deadlines, _date_ranges, _jsonld_events
from .edition_links import _links, _usable, registered_single_page, visible_programme_html
from .models import Candidate, Page
from .utils import clean_space


MATERIALS = "application_materials"
REFERENCES = "application_references"
_CUTOFF = "materials_cutoff"
# These are whole clauses, including the distinction between accepted and
# required documents. Never expose arbitrary text from a linked application.
_CLAUSES = (
    (MATERIALS, r"Please upload an unofficial transcript as a pdf through the online application form\.",
     "Upload an unofficial transcript as a PDF", "在线上传非正式成绩单 PDF"),
    (MATERIALS, r"(?:We accept unofficial transcripts|Unofficial transcripts will be accepted)\.",
     "Unofficial transcripts accepted", "接受非正式成绩单"),
    (MATERIALS, r"Your CV ?, at most two pages\. Your transcript of records\. "
     r"Proof of enrolment at your university, showing your current semester\.",
     "CV (up to 2 pages) · Transcript · Proof of enrolment showing the current semester",
     "简历（不超过 2 页） · 成绩单 · 注明当前学期的在读证明"),
    (REFERENCES, r"Request two letters of recommendation from academic sources\.",
     "2 academic recommendation letters", "2 封学术推荐信"),
    (REFERENCES, r"Two letters of recommendation are required from faculty who are familiar with "
     r"your ability in math/science/engineering\.",
     "2 recommendation letters from faculty familiar with your work in maths, science or engineering",
     "2 封推荐信，由了解你数学、科学或工程能力的教师撰写"),
    (REFERENCES, r"Ask two references(?: \(preferably [a-z]+ and/or [a-z]+ professors who know you well\))? "
     r"to complete the program['’]s special online recommendation form\.",
     "2 referees complete the online recommendation form", "2 位推荐人分别填写在线推荐表"),
    (REFERENCES, r"We require one academic reference, and a second reference \(optional\) may be supplied "
     r"if you use UW[–-]Madison['’]s SROP portal\.",
     "1 academic reference required · A second is optional via UW–Madison SROP",
     "须有 1 份学术推荐，通过 UW–Madison SROP 可选交第 2 份"),
    (REFERENCES, r"We require one reference letter on the ETAP application\. Optionally, we will accept "
     r"up to two additional reference letters for consideration\.",
     "1 letter required via ETAP · Up to 2 additional letters optional",
     "ETAP 申请须有 1 封推荐信，另可选交最多 2 封"),
    (MATERIALS, r"In addition to the application form, applicants must answer short essay questions "
     r"regarding research interests and goals, and submit a resume/CV, unofficial transcripts, and two references\.",
     "Short essays on research interests and goals · CV · Unofficial transcripts",
     "研究兴趣与目标短文 · 简历 · 非正式成绩单"),
)
_PATTERNS = [(key, re.compile(pattern, re.I), en, zh) for key, pattern, en, zh in _CLAUSES]
_CONFLICT = re.compile(
    r"\b(?:withdrawn|postponed|cancelled|canceled|applications? (?:are |is )?(?:now )?closed|"
    r"(?:multiple|two|different|separate) (?:tracks|programs?|cohorts|sessions)|(?:track|plan) [AB12])\b", re.I,
)
_OTHER_SECTION = re.compile(
    r"\b(?:scholarships?|waivers?|grants?|financial aid|funding|past|archives?|after admission|"
    r"optional|exceptions?|only|conditional|former|previous|if|unless|admitted|accepted applicants)\b", re.I,
)


def document_notes(quote: str) -> list[tuple[str, str, str]]:
    """Translate only a complete recognized statement. A reference need not be a letter."""
    for field, pattern, en, zh in _PATTERNS:
        if pattern.fullmatch(quote):
            rows = [("documents" if field == MATERIALS else "references", en, zh)]
            if field == MATERIALS and quote.lower().endswith("and two references."):
                rows.append(("references", "2 references", "2 份推荐意见"))
            return rows
    return []


def _cutoff(text: str, day: date) -> str:
    month = rf"(?:{calendar.month_name[day.month]}|{calendar.month_abbr[day.month]}\.?)"
    pattern = rf"\b{month} 0?{day.day}(?:st|nd|rd|th)?,? {day.year}\b"
    return next((match[0] for match in re.finditer(pattern, text, re.I)), "")


def _returns_to_programme(root: Page, child: Page) -> bool:
    soup = visible_programme_html(child, keep_navigation=True)
    if any(url == root.url for url, _ in _links(child, soup=soup)):
        return True
    # A sitewide header link alone says nothing about the current programme.
    # WordPress marks the exact parent in the active navigation hierarchy.
    return any(a["href"] == root.url for a in soup.select("header nav li.current-menu-parent > a[href]"))


def material_origin(row: Candidate, key: str) -> str:
    """Recheck the stored origin and deadline when consuming a snapshot."""
    origin = row.evidence_sources.get(key, "")
    if (row.source_layer != "1" or not row.programme_key or not origin or not _usable(origin)
            or not row.evidence_excerpts.get(key)):
        return ""
    if origin == row.source_url:
        if key == MATERIALS and dated_notes(row, row.evidence_excerpts[key]) == []:
            return ""
        return origin if key == MATERIALS else ""
    date_quote = row.evidence_excerpts.get(_CUTOFF, "")
    if (row.deadline and row.registry_id and _usable(row.source_url) and not row.sessions
            and urlsplit(origin).netloc == urlsplit(row.source_url).netloc
            and row.evidence_sources.get(_CUTOFF) == origin and date_quote
            and _cutoff(date_quote, row.deadline) == date_quote
            and any(field == key and pattern.fullmatch(row.evidence_excerpts[key])
                    for field, pattern, _, _ in _PATTERNS)):
        return origin
    return ""


def _linked_claims(row: Candidate, root: Page, child: Page, role: str) -> dict[str, str]:
    if (child.stale_if_error or not child.html or not child.source.enabled or child.url != child.source.url
            or child.source.layer != "1" or child.source.source_id != root.source.source_id
            or child.source.programme_key != row.programme_key or not _usable(child.url)
            or child.url not in {url for url, _ in _links(root)}):
        return {}
    if role == "materials":
        # A supplementary page cannot amend a cutoff or make a list of
        # programmes eligible. Require a return link to the exact programme.
        if not _returns_to_programme(root, child):
            return {}
    elif child.url not in {row.evidence_sources.get(key) for key in ("deadline_evidence", "eligibility")}:
        return {}
    soup = visible_programme_html(child)
    for node in soup.select("aside,header,form,address"):
        node.decompose()
    text = clean_space(soup.get_text(" "))
    cutoff = _cutoff(text, row.deadline)
    if (not cutoff or cutoff not in child.text or _CONFLICT.search(text)
            or any(d != row.deadline for d, _ in _all_deadlines(text, row.start_date))):
        return {}
    for heading in [child.title, *(h.get_text(" ") for h in soup.select("h1,h2,h3,h4,h5,h6"))]:
        if re.search(r"\b(?:application|admission|cohort|school|program(?:me)?|summer|requirements?)s?\b", heading, re.I):
            if any(y != str(row.deadline.year) for y in re.findall(r"\b20\d\d\b", heading)):
                return {}
    if role == "materials" and (set(re.findall(r"\b20\d\d\b", text)) != {str(row.deadline.year)}
                                or not re.search(r"(?:applications? received by|application deadline\??:?) "
                                                 + re.escape(cutoff), text, re.I)):
        return {}
    excluded = []
    for title in soup.select("h1,h2,h3,h4,h5,h6"):
        if _OTHER_SECTION.search(title.get_text(" ")):
            # Ignore the entire subsection even when the qualifier is many
            # words away from the instruction or an inner heading intervenes.
            for node in title.find_all_next():
                if re.fullmatch(r"h[1-6]", node.name) and node.name <= title.name:
                    break
                if node.name in {"li", "p", "dd"}:
                    excluded.append(clean_space(node.get_text(" ")))
    matches: dict[str, set[str]] = {}
    for key, pattern, _, _ in _PATTERNS:
        for match in pattern.finditer(text):
            quote = match[0]
            before = text[:match.start()].rstrip()
            if (quote not in child.text or text.count(quote) != 1
                    or any(quote in block for block in excluded)
                    or not re.search(r"(?:[.?!:]|(?:^| )\d\)|\b2 letters of recommendation)$", before, re.I)
                    or _OTHER_SECTION.search(before[-65:])):
                continue
            matches.setdefault(key, set()).add(quote)
    return {key: items.pop() for key, items in matches.items() if len(items) == 1}


def _dated_section(root: Page, row: Candidate) -> str:
    """An application section can precede a separate retrospective on the same page."""
    if (not registered_single_page(root) or not row.start_date or not row.end_date
            or not re.search(r"\brequired application (?:materials|documents)\b", root.text, re.I)):
        return ""
    doc = visible_programme_html(root)
    headings = doc.select("h1,h2,h3,h4,h5,h6")
    labels = [h for h in headings if re.fullmatch(
        r"required application (?:materials|documents):?", clean_space(h.get_text(" ")), re.I,
    )]
    if len(labels) != 1 or len(doc.select("h1")) > 1 or _CONFLICT.search(root.text):
        return ""
    label, = labels
    block = label.parent
    if block.name != "section" or block.find_parent(["aside", "header", "form", "address"]):
        return ""
    title = block.find(["h1", "h2", "h3", "h4"])
    if (not title or title.name >= label.name or block.find() is not title
            or not re.fullmatch(rf"{row.start_date.year} (?:summer |winter |spring |autumn )?"
                                r"(?:program(?:me)?|school) applications:?", clean_space(title.get_text(" ")), re.I)):
        return ""
    listing = label.find_next_sibling()
    if not listing or listing.name not in {"ul", "ol"}:
        return ""
    tail = listing.find_next_sibling()
    if tail and (tail.name != "a" or not re.match(r"Apply\b", clean_space(tail.get_text(" ")), re.I)
                 or tail.find_next_sibling()):
        return ""
    for heading in [root.title, *(h.get_text(" ") for h in headings[:headings.index(title)])]:
        if (_OTHER_SECTION.search(heading) or re.search(r"\b(?:archived|superseded|previously)\b", heading, re.I)
                or set(re.findall(r"\b20\d\d\b", heading)) - {str(row.start_date.year)}):
            return ""
    # Require both edition anchors inside this block and on the whole page.
    # A neighbouring timeline, competing application list or alternate track is ambiguous.
    text = clean_space(block.get_text(" "))
    if (_OTHER_SECTION.search(text) or root.text.count(text) != 1
            or _ITEM.search(root.text.replace(text, " "))
            or not row.duration_evidence or not row.deadline_evidence
            or row.duration_evidence not in text or row.deadline_evidence not in text
            or set(re.findall(r"\b20\d\d\b", text)) != {str(row.start_date.year)}):
        return ""
    ranges = _date_ranges(root.text)
    cutoffs = _all_deadlines(root.text, row.start_date)
    if (ranges != [(row.start_date, row.end_date, row.duration_evidence)]
            or cutoffs != [(row.deadline, row.deadline_evidence)]):
        return ""
    scoped = replace(root, html=str(block), text=text)
    quote = application_materials(scoped, row, ranges, cutoffs, _jsonld_events(root.html))
    expected = clean_space(label.get_text(" ") + " " + listing.get_text(" "))
    return quote if quote == expected and root.text.count(quote) == 1 else ""


def _dated_request(root: Page, row: Candidate) -> str:
    """Keep a checklist together with its own deadline, including any letter extension."""
    if (not registered_single_page(root) or not row.start_date or not row.end_date or not row.duration_evidence
            or not row.deadline_evidence or root.text.count(row.deadline_evidence) != 1
            or not re.search(r"\b(?:prepare and upload|recommenders may submit|and should include)\b", root.text)
            or _CONFLICT.search(root.text) or _jsonld_events(root.html)):
        return ""
    doc = visible_programme_html(root)
    matches = [p for p in doc.select("p") if row.deadline_evidence in clean_space(p.get_text(" "))]
    if len(matches) != 1 or matches[0].find_parent(["aside", "form", "address", "header"]):
        return ""
    anchor, = matches
    section = clean_space(anchor.parent.get_text(" "))
    previous = anchor.find_previous(["h1", "h2", "h3", "h4", "h5", "h6"])
    if (row.duration_evidence not in section.partition(row.deadline_evidence)[0]
            or previous and _OTHER_SECTION.search(clean_space(previous.get_text(" ")))
            or _date_ranges(root.text) != [(row.start_date, row.end_date, row.duration_evidence)]
            or any(day != row.deadline for day, _ in _all_deadlines(root.text, row.start_date))
            or set(re.findall(r"\b20\d\d\b", section)) != {str(row.start_date.year)}
            or re.search(r"\b(?:archive\w*|earlier cohort|last year|superseded|optional|unless|exceptions?)\b",
                         section, re.I)):
        return ""
    quote = clean_space(anchor.get_text(" "))
    if quote.startswith("The application deadline has been extended"):
        siblings = anchor.find_next_siblings(limit=4)
        heading = anchor.find_previous_sibling()
        reminder = "Please be sure all your documents have been submitted by the deadline."
        if (not heading or clean_space(heading.get_text(" ")) != "Application"
                or [p.name for p in siblings] != ["p", "ul", "p", heading.name]
                or len(siblings[1].select("li")) != 6
                or clean_space(siblings[2].get_text(" ")) != reminder):
            return ""
        quote += " " + clean_space(" ".join(p.get_text(" ") for p in siblings[:2]))
    elif quote.endswith("and should include:"):
        items = anchor.find_next_sibling()
        if not items or items.name != "p":
            return ""
        quote += " " + clean_space(items.get_text(" "))
    else:
        quote = quote.removesuffix(" Click here to read more about application submission.")
    if (root.text.count(quote) != 1 or section.count(quote) != 1 or not dated_notes(row, quote)
            or _ITEM.search(root.text.replace(quote, " "))):
        return ""
    return quote


def attach_document_requirements(row: Candidate, pages: list[Page]) -> None:
    """Take at most one registered document, never a free-form linked page."""
    if (row.source_layer != "1" or row.sessions or row.source_conflicts or row.deadline_status != "open"
            or not row.deadline or not row.programme_key or not _usable(row.source_url)
            or row.start_date and (row.start_date.year != row.deadline.year or row.deadline >= row.start_date)
            or any(k in row.evidence_excerpts for k in (MATERIALS, REFERENCES))):
        return
    by_url = {page.url: page for page in pages}
    root = by_url.get(row.source_url)
    if (not root or len(by_url) != len(pages) or root.stale_if_error or not root.html
            or root.source.layer != "1" or root.source.url != row.source_url or not root.source.enabled
            or root.source.source_id != row.registry_id or root.source.programme_key != row.programme_key
            or root.source.source_type != "research_training_provider" or not root.source.health_id
            or root.source.follow_links or root.fetched_at > row.deadline):
        return
    if quote := _dated_section(root, row) or _dated_request(root, row):
        row.evidence_excerpts[MATERIALS] = quote
        row.evidence_sources[MATERIALS] = root.url
        return
    for role in ("materials", "application", "programme"):
        page = by_url.get(root.source.evidence_urls.get(role))
        if not page or page is root or page.fetched_at != root.fetched_at:
            continue
        if claims := _linked_claims(row, root, page, role):
            claims[_CUTOFF] = _cutoff(page.text, row.deadline)
            row.evidence_excerpts.update(claims)
            row.evidence_sources.update(dict.fromkeys(claims, page.url))
            return
