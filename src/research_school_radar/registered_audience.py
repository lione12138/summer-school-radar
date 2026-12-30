"""Recover one literal, edition-bound audience from a registered call."""
from __future__ import annotations

import re

from bs4 import BeautifulSoup, Tag

from .date_extraction import _all_deadlines, _date_ranges
from .edition_links import visible_programme_html
from .models import Candidate, Page
from .utils import clean_space


_HEADING = re.compile(r"h[1-6]")
_LABEL = re.compile(
    r"(?:eligibility(?: criteria| and qualifications| requirements)?|participation requirements|"
    r"who (?:can|should|may) apply)[:?]?", re.I,
)
_REQUIREMENT = re.compile(
    r"\b(?:must (?:be|have|hold|attend)|citizens?|permanent residents?|nationals?|enrolled|years (?:old|of age)|"
    r"undergraduate student|students who have completed)\b", re.I,
)
_DIRECT = re.compile(
    r"\b(?:applicants|participants) must be (?:either )?(?:U\.?S\.? )?citizens?\b|"
    r"\bour program(?:me)? is open only to (?:U\.?S\.? )?citizens?\b|"
    r"^This school is open to [^.]{1,140}students who have completed\b", re.I,
)
_SEPARATE = re.compile(
    r"\b(?:except(?:ion|ions)?(?! the transcript)|unless|alternatively|also eligible|not eligible|"
    r"(?:international|foreign|non-US) (?:students|applicants|nationals)|citizenship|permanent residents?|"
    r"(?:applicants|participants|students|you) (?:must|need to) (?:be|hold|have)|"
    r"(?:may|can) also apply|case.by.case|ineligible|other (?:candidates|applicants) may)\b", re.I,
)


def us_status_or_study(text: str) -> bool:
    """One alternative, never two independent citizenship and enrolment requirements."""
    # Retain literal spelling errors in the evidence. Only the introductory
    # words tolerate transposition or a doubled letter, never the conditions.
    return bool(re.fullmatch(
        r"(?:In order to be el{1,2}igible for this program(?:me)?, )?"
        r"(?:students|studetns|applicants|participants) must either be (?:a )?(?:current )?"
        r"US citizen(?:/| or (?:a )?)permanent resident,? or (?:must )?be studying at "
        r"an? US-based (?:institution|college|university)\.?",
        clean_space(text).replace("U.S.", "US"), re.I,
    ))


def _text(node: Tag) -> str:
    return clean_space(node.get_text(" "))


def _call(doc: BeautifulSoup, row: Candidate, page: Page) -> Tag | None:
    """A subheading may own a single call on an otherwise shared programme page."""
    if len(doc.select("main")) > 1:
        return None
    main = doc.find("main") or doc
    title = clean_space(row.title)
    matches = [h for h in main.find_all(_HEADING) if _text(h) == title]
    if len(matches) > 1 or not title:
        return None
    if not matches:
        if not doc.title or not re.match(re.escape(title) + r"(?:$| [-|–—])", _text(doc.title)):
            return None
    elif matches[0].name != "h1":
        heading, = matches
        block = []
        for node in heading.next_siblings:
            if isinstance(node, Tag) and _HEADING.fullmatch(node.name) and node.name <= heading.name:
                break
            block.append(str(node))
        main = BeautifulSoup("".join(block), "html.parser")

    body = _text(main)
    period = row.duration_evidence
    # The scanner may record other deadlines from neighbouring calls in a suffix.
    cutoff = re.sub(r" \(other dates listed: [\d, -]+\)$", "", row.deadline_evidence)
    if (not row.start_date or not row.end_date or not row.deadline or not period or not cutoff
            or row.deadline >= row.start_date
            or period not in page.text or cutoff not in page.text
            or body.count(period) != 1 or body.count(cutoff) != 1
            or _date_ranges(body) != [(row.start_date, row.end_date, period)]
            or _all_deadlines(cutoff, row.start_date) != [(row.deadline, cutoff)]):
        return None
    calls = re.sub(r"\bcommitment deadline\b", "commitment date", body, flags=re.I)
    if any(day != row.deadline for day, _ in _all_deadlines(calls, row.start_date)):
        return None
    return main


def _section(heading: Tag) -> str:
    """Keep contiguous lists and explanatory paragraphs, including visa exceptions."""
    parts = []
    for node in heading.next_siblings:
        if not isinstance(node, Tag):
            if str(node).strip():
                return ""
            continue
        if _HEADING.fullmatch(node.name):
            break
        if node.name in {"hr", "br"} or not _text(node):
            continue
        if node.name not in {"ul", "ol", "p", "div"} or node.find(_HEADING):
            return ""
        parts.append(_text(node))
    return " ".join(parts)


def _passage(main: Tag) -> str:
    headers = [h for h in main.find_all(_HEADING) if _LABEL.fullmatch(_text(h))]
    if headers:
        # A parent and subheading can introduce one block without intervening text.
        if len(headers) == 2 and headers[0].find_next_sibling() is headers[1]:
            headers = headers[1:]
        return _section(headers[0]) if len(headers) == 1 else ""
    paragraphs = [p for p in main.find_all("p") if _DIRECT.search(_text(p))]
    if len(paragraphs) != 1:
        return ""
    paragraph, = paragraphs
    quote = _text(paragraph)
    following = paragraph.find_next_sibling()
    if following and following.name == "p" and _SEPARATE.search(_text(following)):
        quote += " " + _text(following)
    return quote


def _continuation(main: Tag, row: Candidate) -> str:
    """A second sentence must complete the same, explicitly labelled paragraph."""
    if (row.evidence_sources.get("eligibility") != row.source_url
            or row.evidence_excerpts.get("eligibility", row.eligibility) != row.eligibility
            or re.search(r"\b(?:grant|funding|funded|scholarship|stipend|track|waiver)s?\b", row.eligibility, re.I)
            or not re.fullmatch(r"(?:This|The) [^.?!]*\bprogram(?:me)? is open to (?:undergraduate |graduate )?"
                                r"students\b[^.?!]*\.", row.eligibility, re.I)):
        return ""
    labels = [h for h in main.select("h1,h2,h3,h4,h5,h6,p") if _LABEL.fullmatch(_text(h))]
    if len(labels) != 1:
        return ""
    paragraph = labels[0].find_next_sibling()
    if not paragraph or paragraph.name != "p" or not _text(paragraph).startswith(row.eligibility + " "):
        return ""
    following = paragraph.find_next_sibling()
    if following and not (_HEADING.fullmatch(following.name) or re.fullmatch(
            r"(?:Benefits|How to apply|Application materials|Important dates):?", _text(following), re.I)):
        return ""
    quote = _text(paragraph)[len(row.eligibility):].strip()
    return quote if us_status_or_study(quote) else ""


def registered_audience(page: Page, row: Candidate, *, supplement: bool = False) -> str:
    """The caller verifies registry ownership and publication status before extraction."""
    if not page.html or page.stale_if_error or row.source_url != page.url:
        return ""
    doc = visible_programme_html(page)
    for node in doc.select("aside, form"):
        node.decompose()
    main = _call(doc, row, page)
    if main is None:
        return ""
    quote = _continuation(main, row) if supplement else _passage(main)
    body = _text(main)
    if (not 20 <= len(quote) <= 1600 or not _REQUIREMENT.search(quote)
            or supplement and page.text.count(row.eligibility + " " + quote) != 1
            or page.text.count(quote) != 1 or body.count(quote) != 1):
        return ""
    before, _, after = body.partition(quote)
    if _SEPARATE.search(before + " " + after):
        return ""
    if re.search(r"\b(?:formerly|previously|last year|past (?:years?|participants)|archive|"
                 r"(?:funded|scholarship|grant|stipend) applicants)\b|…|\.{3}", quote, re.I):
        return ""
    # Asterisked eligibility conditions need a visible, non-exclusionary footnote.
    if "*" in quote and (quote.count("*") != 1 or not re.search(
        r"\*[A-Z]\w+ students enrolled in [^.]{1,100} may apply for additional support from\b", after,
    )):
        return ""
    academic = f"{row.start_date.year - 1}-{row.start_date.year % 100:02d}"
    dated = re.sub(rf"\bacademic year {academic}\b", "", quote)
    if set(re.findall(r"\b20\d\d\b", dated)) - {str(row.start_date.year)}:
        return ""
    seen_title = False
    for header in main.find_all(_HEADING):
        label = _text(header)
        if label == row.title:
            seen_title = True
            continue
        if not label or label not in before:
            continue
        if seen_title and header.name == "h1":
            return ""
        if re.search(r"\b(?:archive|previous|former|past|scholarships?|fellowships?|internships?|"
                     r"(?:other|another|additional) program(?:me)?|funding eligibility)\b", label, re.I):
            return ""
        if set(re.findall(r"\b20\d\d\b", label)) - {str(row.start_date.year)}:
            return ""
    return quote

_VISITING = re.compile(
    r"The (?P<title>(?P<host>[A-Z][a-z]{2,30}) [A-Z][\w -]{4,90} Program(?:me)?) is an? "
    r"(?P<weeks>[1-9]\d?)-week, in-person summer research experience for non-(?P=host) "
    r"undergraduate students interested in exploring careers in [a-z -]{3,60}\."
)


def visiting_scope(root: Page, row: Candidate) -> tuple[str, str] | None:
    """Pair a current call's external-student audience with its complete academic criteria."""
    if ("research experience for non-" not in root.text or not row.start_date or not row.end_date
            or not row.deadline or not row.duration_evidence or not row.deadline_evidence
            or root.stale_if_error or row.source_url != root.url):
        return None
    doc = visible_programme_html(root)
    main = doc.find("main") or doc
    headings = main.find_all(_HEADING)
    if (not headings or _text(headings[0]) != row.title or headings[0].name != "h1"
            or len(doc.select("main")) > 1):
        return None
    descriptions = [m for p in main.find_all("p") if (m := _VISITING.fullmatch(_text(p)))]
    if len(descriptions) != 1:
        return None
    intro, = descriptions
    body = _text(main)
    quote = intro[0]
    criteria = _passage(main)
    if (intro["title"] != row.title or not row.organizer.startswith(intro["host"] + " ")
            or not 0 <= int(intro["weeks"]) * 7 - ((row.end_date - row.start_date).days + 1) <= 2
            or not 40 <= len(criteria) <= 1000 or not _REQUIREMENT.search(criteria)
            or any(root.text.count(s) != 1 or body.count(s) != 1
                   for s in (quote, criteria, row.duration_evidence, row.deadline_evidence))):
        return None
    before, _, after = body.partition(quote)
    # Interview windows are not competing courses. Later alumni sections can
    # name earlier years, so bind the description to the dated call above it.
    dates = re.sub(r"\b(?:Virtual )?[Ii]nterviews?: [A-Z][a-z]+ \d{1,2}[-–]\d{1,2}, 20\d\d\b", "", before)
    if (_date_ranges(dates) != [(row.start_date, row.end_date, row.duration_evidence)]
            or _all_deadlines(body, row.start_date) != [(row.deadline, row.deadline_evidence)]
            or row.deadline_evidence not in before or criteria not in after
            or not re.search(rf"\bIn summer {row.start_date.year}, the program\b", after.partition(criteria)[0])
            or re.search(r"\b(?:archive|previously|last year|former|except|unless|only|waiver|also eligible)\b",
                         before.partition(row.duration_evidence)[2] + " " + after.partition(criteria)[0], re.I)
            or _SEPARATE.search(after.replace(criteria, ""))):
        return None
    for heading in headings[1:]:
        if _LABEL.fullmatch(_text(heading)):
            break
        if heading.name == "h1" or re.search(r"\b(?:archive|past|previous|20\d\d)\b", _text(heading), re.I):
            return None
    return quote, criteria
