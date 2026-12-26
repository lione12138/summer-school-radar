"""Read narrowly scoped claims from a confirmed edition child. No network or page discovery."""
from __future__ import annotations

from copy import deepcopy
import re

from bs4 import BeautifulSoup, Tag

from .date_extraction import _all_deadlines, _date_ranges, _jsonld_events, application_opening
from .evidence import record_origin
from .extract import _applications_closed, _deadline_status_from_text, _target_level
from .eligibility import programme_audience
from .linked_costs import cost_fields
from .models import Candidate, Page
from .run_date import current_date
from .session_extraction import extract_programme_sessions
from .utils import clean_space


def missing_roles(row: Candidate) -> set[str]:
    missing = set()
    if (not row.deadline and not row.deadline_evidence
            or not (row.start_date or row.end_date or row.duration_days or row.duration_evidence)):
        missing.add("dates")
    if row.fee_eur is None and not (row.fee or row.fee_evidence):
        missing.add("fees")
    if row.funding_available is None and not (row.funding_evidence or row.funding_type or row.funding_scope):
        missing.add("funding")
    if not row.eligibility:
        missing.add("eligibility")
    return missing


_TEACHING = re.compile(
    r"(?:^(?:important |key )?dates|(?:course|school|program(?:me)?|teaching|training|event) "
    r"(?:dates?|period|(?:will )?(?:run|runs|take place|be held)(?: from)?))\s*[:\-–]?\s*$", re.I,
)
_CUTOFF = re.compile(
    r"^(?:(?:application|registration) deadline|applications? close|apply by|deadline for (?:general )?"
    r"(?:applications?|registration))\b", re.I,
)
_RESTRICTED = re.compile(
    r"\b(?:funding|grants?|bursaries|travel|scholarships?|visa|early[- ]bird|financial (?:aid|support)|"
    r"abstracts?|accommodation|payment|late|international|domestic|local|non[- ]?eu)\b", re.I,
)
_LEVEL = re.compile(
    r"\b(?:ph\.?d\.?|doctoral|postdocs?|postdoctoral|graduate|undergraduate|postgraduate|"
    r"master(?:['’]s|s)?|msc|bachelor(?:['’]s|s)?|early[- ]career|researchers?)\b", re.I,
)
APPLICATION_ROUTE = re.compile(
    r"\b(?:apply (?:now|here|online|via|by|at|using|through|for)|how to apply|submit (?:an? |your )?application|"
    r"(?:applications?|registration) (?:form|portal|open|is open|are open)|register (?:here|now|online|via))\b", re.I,
)


def _dates(text: str, row: Candidate, year: int, *, faq: bool) -> dict:
    values = {}
    ranges, deadlines = _date_ranges(text), _all_deadlines(text)
    if len(ranges) > 1 or len(deadlines) > 1:
        return {}
    if ranges:
        start, end, excerpt = ranges[0]
        before = text.partition(excerpt)[0]
        if not (start.year == end.year == year and current_date() < start <= end
                and (faq or _TEACHING.search(before)) and str(year) in excerpt
                and not re.search(r"\b(?:arrival|accommodation|housing|tentative|provisional|payment|hotel|check-in|"
                                  r"application (?:period|window)|registration (?:period|window))\b", before, re.I)):
            return {}
        if not (row.start_date or row.end_date or row.duration_days or row.duration_evidence):
            values.update(start_date=start, end_date=end, duration_days=(end - start).days + 1,
                          duration_evidence=excerpt)
    if deadlines:
        deadline, excerpt = deadlines[0]
        start = values.get("start_date", row.start_date)
        if (not _CUTOFF.search(excerpt) or str(deadline.year) not in excerpt
                or _RESTRICTED.search(text) or not start or not current_date() <= deadline <= start
                or deadline.year not in (year - 1, year)):
            return {}
        if not row.deadline and not row.deadline_evidence:
            values.update(deadline=deadline, deadline_evidence=excerpt, deadline_status="open")
    return values


_QUESTIONS = {
    "fees": r"(?:what (?:is|are) the |how much (?:is|are) the )(?:(?:registration|course|participation|tuition) )?fees?",
    "funding": r"(?:is (?:financial (?:support|aid)|funding)|are (?:scholarships|travel grants)) available",
    "eligibility": r"who (?:can apply|is eligible(?: to apply)?|may apply|can participate)",
    "dates": r"(?:when (?:is|does|will) the (?:school|course|programme)(?: run| take place| start and end)?"
             r"|what are the (?:course|school|programme) dates|what is the application deadline)",
}


def _answer(node: Tag) -> str:
    if node.name == "summary":
        if node.parent.name != "details" or node.parent.select_one("details, h2, h3, h4"):
            return ""
        return clean_space(node.parent.get_text(" "))
    blocks = [node]
    for child in node.next_siblings:
        if not isinstance(child, Tag):
            if str(child).strip():
                return ""
            continue
        if child.name in {"dt", "h2", "h3", "h4"}:
            break
        if child.name not in ({"dd"} if node.name == "dt" else {"p", "ul", "ol"}):
            return ""
        blocks.append(child)
    return clean_space(" ".join(block.get_text(" ") for block in blocks)) if len(blocks) > 1 else ""


def _faq(page: Page) -> dict[str, str]:
    """One labelled, contiguous Q&A per role. Never borrow a neighbouring answer."""
    soup = BeautifulSoup(page.html, "html.parser")
    answers = {}
    for node in soup.select("summary, dt, h2, h3, h4"):
        question = clean_space(node.get_text(" "))
        if question not in page.text or not question.endswith("?"):
            continue
        for role, pattern in _QUESTIONS.items():
            if not re.fullmatch(pattern, question[:-1], re.I):
                continue
            text = _answer(node)
            if role in answers or text == question or text not in page.text:
                answers[role] = ""
            else:
                answers[role] = text
    return answers


def _eligibility(text: str) -> dict:
    # A long dedicated page can contain an independent scholarships
    # section. Keep only a self-contained, unambiguous admission statement.
    if len(text) > 600 or re.search(r"\b(?:scholarships?|grants?|funding)\b", text, re.I):
        text = programme_audience(text)
    if (not 20 <= len(text) <= 600 or not _LEVEL.search(text)
            or re.search(r"\b(?:scholarships?|grants?|bursar\w+|funding|waivers?|last (?:year|edition)|"
                         r"previous(?:ly)?|attended|were eligible|to be (?:announced|confirmed))\b", text, re.I)
            or not re.search(r"\b(?:eligible|eligibility|open to|applicants? must|(?:can|may) apply|"
                             r"who (?:can participate|can apply|may apply|is eligible))\b", text, re.I)):
        return {}
    answer = re.sub(r"^(?:eligibility(?: criteria| requirements)?|who (?:may|can) apply)[?:]?\s+", "", text, flags=re.I)
    return {"eligibility": answer, "target_level": _target_level(answer)}


def _conflict(row: Candidate, page: Page, text: str) -> Candidate:
    result = deepcopy(row)
    result.discovery_verified = False
    result.source_conflicts.append(f"{page.url} — {text}")
    return result


def closed_call(text: str) -> bool:
    """A persistent 'Apply now' button must not outweigh a direct closure notice."""
    return _applications_closed(text) or bool(re.search(
        r"\bapplications? (?:are |is |have )?(?:now )?closed\b", text, re.I,
    ))


def teaching_only(row: Candidate, page: Page, year: int) -> dict:
    """A provisional schedule can only be used with a separately verified application."""
    if row.start_date or row.deadline or _all_deadlines(page.text) or closed_call(page.text):
        return {}
    return _dates(page.text, row, year, faq=False)


def supplement_call(row: Candidate, parent: Page, calendar: Page, call: Page,
                    profile: dict, year: int) -> tuple[Candidate, list[str]]:
    """Stage the teaching interval privately until the separate application passes every check."""
    dates = teaching_only(row, calendar, year)
    if (not dates or not APPLICATION_ROUTE.search(call.text) or closed_call(call.text) or closed_call(parent.text)
            or _date_ranges(call.text) or len(_all_deadlines(call.text)) != 1
            or re.search(r"\b(?:fees?|tuition|funding|scholarships?|grants?|online.only|virtual|hybrid)\b",
                         f"{calendar.text} {call.text}", re.I)):
        return row, []
    staged, fields = apply_supplement(row, calendar, dates)
    if fields != ["duration"]:
        return row, []
    result, added = supplement(staged, parent, call, "dates", {"dates"}, profile, year, schedule=calendar)
    if added != ["deadline"]:
        return row, []
    result.application_link = call.url
    record_origin(result, "application_link", call.url)
    return result, ["deadline", "application_link"]


def supplement(row: Candidate, parent: Page, page: Page, role: str, allowed: set[str],
               profile: dict, year: int, *, schedule: Page | None = None) -> tuple[Candidate, list[str]]:
    """Return an independent candidate. Any directly contradictory schedule blocks publication."""
    content = page.text
    # A title such as "River Summer School 2027 – Fees" is identity, not part
    # of the price. Retain a plain label when it is needed to interpret the value.
    if re.search(r"\b20\d{2}\b", page.title):
        content = content.removeprefix(page.title).strip()
    content = content.removeprefix(parent.title + " ").removesuffix(" " + parent.title).strip()
    sections = _faq(page) if role == "faq" else {role: content}
    values = {}
    for key, text in sections.items():
        if not text or key not in allowed:
            continue
        if key == "dates":
            values.update(_dates(text, row, year, faq=role == "faq"))
        elif key == "eligibility":
            values.update(_eligibility(text))
        else:
            values.update(cost_fields(text, key, profile))
    if not values:
        return row, []
    start, end = values.get("start_date", row.start_date), values.get("end_date", row.end_date)
    deadline = values.get("deadline", row.deadline)
    if not (start and end and start.year == end.year == year and current_date() < start <= end
            and deadline and current_date() <= deadline <= start):
        return row, []
    if ("deadline" in values and (not APPLICATION_ROUTE.search(parent.text)
            or row.application_link.rstrip("/") != parent.url.rstrip("/"))):
        return row, []
    if row.deadline_evidence and row.deadline_evidence in parent.text:
        prefix = parent.text.partition(row.deadline_evidence)[0]
        if _RESTRICTED.search(prefix.rsplit(".", 1)[-1][-65:]):
            return row, []
    if "fee" in values and re.search(
        r"\b(?:(?:tuition|registration|participation) (?:is )?free|no (?:registration |tuition )?fee)\b",
        parent.text, re.I,
    ) and values["fee_eur"] != 0:
        return _conflict(row, page, values["fee_evidence"]), []
    for doc in (parent, page, schedule):
        if doc is None:
            continue
        for first, last, quote in _date_ranges(doc.text):
            if (first, last) != (start, end):
                return _conflict(row, doc, quote), []
        for cutoff, quote in _all_deadlines(doc.text):
            if cutoff != deadline and _CUTOFF.search(quote) and not _RESTRICTED.search(doc.text):
                return _conflict(row, doc, quote), []
        if any(event["sessions"] or (event["start_date"], event["end_date"]) != (start, end)
               for event in _jsonld_events(doc.html)):
            return row, []
        if extract_programme_sessions(doc.text, doc.html):
            return row, []
        opening = application_opening(doc.text, deadline)
        if (opening and opening[0] > current_date()
                or _deadline_status_from_text(doc.text, deadline) != "open"):
            return row, []
    return apply_supplement(row, page, values)


def apply_supplement(row: Candidate, page: Page, values: dict) -> tuple[Candidate, list[str]]:
    """Attach validated claims and their verbatim excerpts to a private copy."""
    if not values:
        return row, []
    fields = [key for key in ("duration", "deadline", "fee", "funding") if key + "_evidence" in values]
    if "eligibility" in values:
        fields.append("eligibility")
    result = deepcopy(row)
    result.discovery_verified = False
    for name, value in values.items():
        setattr(result, name, value)
    for key in fields:
        excerpt = values[key if key == "eligibility" else key + "_evidence"]
        if not excerpt or excerpt not in page.text:
            return row, []
        record_origin(result, key, page.url)
        result.evidence_excerpts[key] = excerpt
    for key in ("start_date", "end_date", "target_level"):
        if key in values:
            record_origin(result, key, page.url)
    financial = result.fee_eur is not None or result.funding_available is True
    result.extraction_confidence = (2 + (result.mode != "uncertain") + financial) / 4
    return result, fields
