"""Recognise a fixed supervised student intake without inferring attendance."""
from __future__ import annotations

from datetime import date
import re

from .date_extraction import _all_deadlines, _NAMED_DATE, _safe_parse_date, application_opening
from .models import Page
from .run_date import current_date
from .urls import safe_external_url
from .utils import clean_space


def _links(soup, label: str) -> list[str]:
    return [a["href"] for a in soup.select('a[href^="https://"]')
            if clean_space(a.get_text(" ")).rstrip(" >").casefold() == label and safe_external_url(a["href"])]


def _parallel_calls(soup, text: str, start: date, span: str, staff_deadline: str) -> dict:
    """Keep a student due date separate from the faculty call for project proposals."""
    headings = [clean_space(h.get_text(" ")) for h in soup.select("h2, h3")]
    calls = [h for h in headings if h.endswith(" - Summer Research Program Application")]
    if len(calls) != 1:
        return {}
    name = calls[0].removesuffix(" - Summer Research Program Application")
    faculty = name + " - Faculty Call for Proposals"
    if (not name or headings.count(faculty) != 1 or headings.index(faculty) != headings.index(calls[0]) + 1
            or text.count(calls[0]) != 1 or text.count(faculty) != 1):
        return {}
    student, _, staff = text.partition(calls[0])[2].partition(faculty)
    staff = re.split(r"\bfaculty proposal form\b", staff, maxsplit=1, flags=re.I)[0]
    students, mentors = _links(soup, "student application"), _links(soup, "faculty proposal form")
    if (len(students) != 1 or len(mentors) != 1 or students == mentors
            or "student application" not in student.casefold() or "faculty proposal form" in student.casefold()
            or not re.search(rf"\bresearch mentors during summer {start.year}\b", staff, re.I)
            or not re.search(r"\bsubmit [^.!?]{0,60}projects for consideration\b", staff)
            or not re.search(rf"\bproposal application for Summer {start.year} [^.!?]{{0,100}}"
                             rf"\b{re.escape(staff_deadline)}\b", staff)
            or len(re.findall(r"\bapplications? (?:for summer \d{4} )?(?:will )?open\b", text, re.I)) != 1):
        return {}
    criteria = re.search(rf"The research experience in {re.escape(name)} is for undergraduates [^.!?]{{3,140}}\.", student)
    limits = re.search(r"The program is open to eligible students [^.!?]{4,200}\.", student)
    support = re.search(rf"The summer research program will run {re.escape(span)} "
                        r"and offers a stipend, housing, and travel support\.", student)
    window = re.search(rf"Applications for Summer {start.year} will open on ({_NAMED_DATE})\s*, "
                       rf"with a ({_NAMED_DATE}) due date\b", student)
    if not (criteria and limits and support and window and text.casefold().count("due date") == 1):
        return {}
    return dict(title=calls[0].removesuffix(" Application"), eligibility=f"{criteria[0]} … {limits[0]}",
                summary=criteria[0], application_opens=_safe_parse_date(window[1]),
                opening_evidence=window[0], deadline=_safe_parse_date(window[2]), deadline_evidence=window[0],
                funding_available=True, funding_evidence=support[0],
                funding_type=["stipend", "accommodation support", "travel grant"])


def _project_terms(soup, text: str, span: str) -> dict:
    """Require student participation in faculty research or a mentored research presentation."""
    headings = [clean_space(h.get_text(" ")) for h in soup.select("h1")]
    if len(headings) != 1:
        return {}
    title = headings[0]
    if re.fullmatch(r"[\w &-]{2,90} REU", title):
        training = re.search(r"\b(?:The [A-Z-]+ )?(?:fellows|participants|students) will be mentored by a [^.!?]{0,45}faculty "
                             r"[^.!?]{0,185}and will be offered the [^.!?]{0,40}opportunity to perform "
                             r"(?:cutting-edge )?research [^.!?]{5,150}\.", text)
        criteria = re.search(r"Applicants should list [^.!?]{1,50}groups of interest and read the "
                             r"eligibility and support information for [^.!?]{1,90}\.", text)
        if training and criteria and span.startswith("Program Start Date:") and len(_links(soup, "apply now")) == 1:
            return dict(title=title, eligibility=criteria[0], summary=training[0], funding_scope=criteria[0])
    if title == "Summer Research Program" and f"Program dates: {span}" in text:
        criteria = re.search(r"The Summer Research Program is open to students who have completed "
                             r"[^.!?]{5,90}year of college\. Students who [^.!?]{5,100}are not eligible to apply\.", text)
        training = re.search(r"Our Summer Scholars Program offers undergraduate students the opportunity "
                             r"to engage in [^.!?]{2,85}research [^.!?]{4,240}\.", text)
        if (criteria and training and "Scholars gain hands-on research experience" in text
                and re.search(r"Through [^.!?]{1,60}research experiences, mentorship,", text)
                and re.search(r"research symposium where each scholar will give a [^.!?]{0,30}presentation "
                              r"on their research completed during the program\.", text)
                and "How to apply" in text):
            limits = re.search(r"A limited number of paid and unpaid internships will be awarded based on available "
                               r"funding\.(?: Students will be responsible for their own housing during the program\.)?", text)
            return dict(title=title, eligibility=criteria[0], summary=training[0],
                        funding_scope=limits[0] if limits else "")
    return {}


def student_intake(page: Page, soup, text: str, period: tuple[date, date, str],
                   conflict: re.Pattern, as_of: date | None) -> dict:
    start, end, span = period
    host = page.title.rpartition(" | ")[2]
    if (not re.fullmatch(r"[A-Z][\w'-]*(?: [A-Z][\w'-]*){0,3} University", host)
            or host not in text or not re.search(r"\bundergrad(?:s|uates?)\b", text, re.I)
            or not 5 <= start.month <= end.month <= 9 or str(start.year) not in span
            or any(year != str(start.year) for year in re.findall(r"\bsummer (20\d{2})\b", text, re.I))):
        return {}
    # These phrases refer to research subject matter and mixed compensation.
    # Keep the full conflict check on any other mode or funding language.
    check = re.sub(r"\b(?:virtual reality|hybrid integrated silicon|paid and unpaid internships)\b", "", text, flags=re.I)
    if conflict.search(check) or re.search(
        r"\b(?:flexible (?:start|schedule|timing|duration)|choose (?:your|their) own|multiple (?:cohorts|sessions)|"
        r"past (?:call|summer)|previous (?:year|summer)|archived?|apply by|applications? (?:close|due|are due)|"
        r"(?:not|no longer) open|no (?:mentors?|mentorship|supervision)|(?:middle|primary) school)\b", text, re.I,
    ):
        return {}
    deadlines = _all_deadlines(text, start)
    if len(deadlines) != 1 or len(re.findall(r"\bdeadline\b", text, re.I)) != 1:
        return {}
    cutoff, quote = deadlines[0]
    if cutoff.year != start.year or cutoff >= start:
        return {}
    if re.fullmatch(rf"Application deadline: {_NAMED_DATE}", quote, re.I):
        # A substring of e.g. "Faculty application deadline" is not a
        # standalone student deadline, even when no other date is listed.
        if not any(clean_space(item.get_text(" ")).rstrip(".") == quote for item in soup.select("p, li")):
            return {}
        weeks = re.findall(r"\bProgram Length: (\d{1,2}) weeks\b", text, re.I)
        if (len(weeks) != 1 or not 0 <= 7 * int(weeks[0]) - (end - start).days - 1 <= 2
                or "due date" in text.casefold() or not (terms := _project_terms(soup, text, span))):
            return {}
        terms.update(deadline=cutoff, deadline_evidence=quote, funding_available=None,
                     funding_type=[], funding_evidence="")
        if re.search(r"\bApplications open\b", text, re.I):
            notice = application_opening(text, cutoff)
            if not notice:
                return {}
            terms.update(application_opens=notice[0], opening_evidence=notice[1])
    else:
        terms = _parallel_calls(soup, text, start, span, quote)
        if not (terms and terms["application_opens"] and terms["deadline"]):
            return {}
    deadline = terms["deadline"]
    opening = terms.get("application_opens")
    if (deadline.year != start.year or deadline >= start or (opening and not 0 < (deadline - opening).days <= 365)
            or any(piece not in page.text for key in ("deadline_evidence", "opening_evidence", "eligibility",
                                                      "summary", "funding_evidence", "funding_scope")
                   for piece in terms.get(key, "").split(" … "))):
        return {}
    if opening:
        today = as_of or current_date()
        terms["deadline_status"] = "not_open" if today < opening else "open" if today <= deadline else "closed"
    return dict(terms, organizer=host, attendance_unconfirmed=True)
