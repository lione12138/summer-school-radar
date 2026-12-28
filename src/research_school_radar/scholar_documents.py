"""Cross-check a residential scholars call, its calendar, applicant rules and benefits."""
from __future__ import annotations

from datetime import timedelta
import re

from .date_extraction import _MONTH_NAME, _NAMED_DATE, _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date
from .edition_links import _links, _usable, visible_programme_html
from .evidence import record_origin
from .extract import _deadline_status, _region_priority
from .financial_evidence import AWARD_RESTRICTION, SCHOLAR_TRAVEL
from .models import Candidate, Page
from .paired_intake import _AMOUNT, _AWARD_CONFLICT
from .parse import is_excluded_programme
from .stipend_terms import WEEKS
from .topic_taxonomy import classify_topics
from .utils import clean_space


_STOP = re.compile(
    r"\b(?:archived?|closed|postponed|cancell?ed|withdrawn|suspended|provisional|tentative|extended|"
    r"not (?:yet )?open|no longer|fully booked|sold out|waiting list|waitlist|"
    r"remote(?:ly)?|virtual(?:ly)?|hybrid|online(?! application)|optional|"
    r"fees?|tuition|self[- ]funded|must pay|no (?:funding|stipend)|only (?:for|available|to)|"
    r"not (?:mandatory|required|provided|guaranteed)|subject to|limited|competitive|conditional|"
    r"(?:selected|eligible) (?:scholars|participants)|restricted to|reserved for|"
    r"stipend (?:is )?(?:only|unavailable|not|withdrawn)|"
    r"(?:mandatory|registration|participation|programme) (?:payment|charge|cost)s?)\b", re.I,
)
_DUE = re.compile(rf"\bApplication deadline: ({_NAMED_DATE}), (?:[01]\d|2[0-3]):[0-5]\d (?:GMT|BST)\b")
_OTHERS = re.compile(
    rf"the 'Reference request' form submitted by the applicant's referee \(deadline ({_NAMED_DATE})\) "
    rf"the 'Project supervisor support' form submitted by the applicant's proposed Project Supervisor "
    rf"\(deadline ({_NAMED_DATE})\)"
)
_DAY = rf"\d{{1,2}} {_MONTH_NAME}"
_PERIOD = re.compile(rf"\b(20\d\d) ([A-Z][\w-]+) [A-Z]{{2,8}} Dates: ({_DAY}) \(arrive ({_DAY})\) [-–] ({_DAY})\b")


def _documents(root: Page, application: Page, details: Page, support: Page):
    # Registry ownership, freshness and URL checks run before this join.
    pages = (root, application, details, support)
    urls = {page.url for page in pages}
    bodies = []
    for page in pages:
        if _jsonld_events(page.html) or _STOP.search(page.text) or _AWARD_CONFLICT.search(page.text):
            return
        doc = visible_programme_html(page, keep_navigation=True)
        if (len(doc.select("main")) != 1 or len(doc.select("main h1")) != 1
                or not urls - {page.url} <= {u for u, _ in _links(page, soup=doc)}):
            return
        for menu in doc.main.select("nav"):
            menu.decompose()
        text = clean_space(doc.main.get_text(" "))
        if (not doc.main.h1 or not text or text not in page.text or is_excluded_programme(text)
                or not page.title.startswith(clean_space(doc.main.h1.get_text(" ")) + " | ")):
            return
        if page is root:
            forms = [a["href"] for a in doc.main.select("a[href]") if clean_space(a.get_text(" ")) == "application form"]
            if (len(forms) != 1 or not _usable(forms[0])
                    or doc.main.select_one('a[aria-disabled=true], a[disabled]')):
                return
        bodies.append(text)
    return (*bodies, forms[0])


def _schedule(text: str, year: int, city: str, title: str, host: str):
    """The arrival and the required, later symposium are not research days."""
    slots = list(_PERIOD.finditer(text))
    if len(slots) != 1 or slots[0].groups()[:2] != (str(year), city):
        return
    slot = slots[0]
    start, arrival, end = (_safe_parse_date(f"{value} {year}") for value in slot.groups()[2:])
    intro = re.search(rf"The ({city} {title}) offers undergraduate students [^.]+ an? ([a-z]+) week "
                      rf"research project within one of the laboratories at the {host}\.", text)
    if (not start or not arrival or not end or arrival + timedelta(days=1) != start or not intro
            or not 0 <= 7 * WEEKS.get(intro[2], 0) - (end - start).days - 1 <= 2):
        return
    periods = _date_ranges(text)
    if len(periods) != 1:
        return
    meet, finish, quote = periods[0]
    attendance = re.search(
        r"The symposium will take place immediately following the summer programme, from " + re.escape(quote)
        + rf"\s*\. [^.]+\. The symposium will take place in [^.]+\. Attendance at the Annual Symposium "
          rf"is obligatory for those accepting a place on the {title}\.", text,
    )
    residence = f"Accommodation will be provided at a {city} college; scholars will live together at the college throughout the programme."
    if (not attendance or not 1 <= (meet - end).days <= 7 or not 1 <= (finish - meet).days <= 6
            or finish.year != year or f"{intro[0]} {slot[0]} {residence}" not in text):
        return
    # The public date quote includes arrival and both sets of dates. The lab
    # duration stays separate from the gap and the required follow-up meeting.
    span = text[slot.start():attendance.start() + attendance[0].index(quote) + len(quote)]
    if len(span) <= 1000:
        return start, end, span, intro[0], attendance[0]


def _award(text: str, name: str, host: str, city: str):
    # The laboratory allocation is neither a fee nor money paid to the student.
    award = re.search(
        rf"Accommodation (All {name} will be housed in a {city} college, free of charge\. "
        rf"Financial award {name} at the {host} will receive a stipend in line with the national minimum wage requirements\.) "
        r"Laboratory expenses Your research lab will be allocated £[1-9]\d*(?:,\d{3})* to contribute to laboratory expenses\. "
        r"Travel (" + SCHOLAR_TRAVEL.pattern + ")",
        text,
    )
    if not award or award["city"] != city or AWARD_RESTRICTION.search(text):
        return
    # A second clause about these benefits may qualify or replace the promise.
    other = text[:award.start()] + text[award.end():]
    if re.search(r"\b(?:stipends?|grants?|scholarships?|travel|housing|accommodation|awards?|funding|"
                 r"bursar(?:y|ies)|financial support|only|subject to)\b", other, re.I):
        return
    return award[1], award[2]


def scholar_documents(root: Page, application: Page | None, details: Page | None, profile: dict,
                      support: Page | None = None) -> Candidate | None:
    """Only the dated guide and dated programme can anchor their undated sibling pages."""
    if not application or not details or not support:
        return None
    docs = _documents(root, application, details, support)
    if not docs:
        return None
    call, rules, programme, benefits, form = docs
    heading = re.fullmatch(r"The ([A-Z][\w-]+) Programme \| ([\w-]+ Scholars) Programme", details.title)
    if not heading:
        return None
    city, scholars = heading.groups()
    host, title = f"University of {city}", f"{scholars} Programme"
    if (root.source.name != f"{host} {title}" or root.title != "Guide to applying | " + title
            or application.title != "Eligibility | " + title or support.title != "What's Included | " + title
            or not re.fullmatch(rf"https://{city.lower()}\.eu\.qualtrics\.com/jfe/form/SV_[a-zA-Z0-9]+", form)):
        return None
    notice = re.match(r"Guide to applying Applications for the (20\d\d) cohort are now open\.", call)
    due, others = _DUE.search(call), _OTHERS.search(call)
    if (not notice or not due or not others or call.lower().count("deadline") != 3
            or f"Applying Submit your application form . {due[0]}" not in call
            or f"an academic at the {host} who has agreed to support your application and host you in their lab" not in call
            or "Applications are invalid if the supervisor has not agreed to support the applicant" not in call):
        return None
    year = int(notice[1])
    deadline, referee, supervisor = map(_safe_parse_date, [due[1], *others.groups()])
    if (not deadline or not referee or referee != supervisor or not 0 < (referee - deadline).days <= 14
            or any(y != str(year) for y in re.findall(r"\b20\d\d\b", " ".join(docs[:-1])))
            or {d for d, _ in _all_deadlines(root.text)} != {deadline, referee}
            or any(_all_deadlines(p.text) for p in (details, application, support))
            or any(_date_ranges(p.text) for p in (root, application, support))
            or _date_ranges(details.text) != _date_ranges(programme)
            or _PERIOD.findall(details.text) != _PERIOD.findall(programme)
            or any(_AMOUNT.search(p.text) for p in (root, application, details))
            or len(_AMOUNT.findall(support.text)) != 2):
        return None
    schedule = _schedule(programme, year, city, title, host)
    award = _award(benefits, scholars, host, city)
    conditions = re.search(
        r"Applicants must be undergraduates: enrolled in colleges or universities in Europe [^!?]{100,750}"
        r"have secured the support of a Project Supervisor\. [^!?]{5,450}"
        r"applicants must be able to attend the full programme, including the symposium\. [^!?]{5,350}"
        r"Eligible students must attend a college or university in a country that is participating in the Bologna Process\.",
        rules,
    )
    if (not schedule or not award or not conditions or not referee < schedule[0]
            or conditions[0].count("Applicants must not:") != 1
            or f"The aim of the {title} in {city}" not in rules):
        return None
    start, end, span, intro, symposium = schedule
    topic = classify_topics(title, programme, profile.get("preferred_topics", []))
    row = Candidate(
        title=root.source.name, organizer=host, type="summer_research_programme", source_layer=root.source.layer,
        registry_id=root.source.source_id, region_priority=_region_priority(root.source.region, profile),
        source_url=root.url, application_link=root.url, mode="in-person", mode_evidence=symposium, location=city,
        eligibility=conditions[0], target_level="undergraduate", summary=intro,
        start_date=start, end_date=end, duration_days=(end - start).days + 1, duration_evidence=span,
        deadline=deadline, deadline_evidence=due[0], deadline_status=_deadline_status(deadline),
        fee="", fee_eur=None, funding_available=True, funding_type=["stipend", "accommodation support", "travel grant"],
        funding_evidence=award[0], funding_scope=award[1],
        topic_keywords=topic.primary + topic.secondary, primary_topics=topic.primary, secondary_topics=topic.secondary,
        topic_evidence=topic.evidence, recommendation_reason="", risk_points="", extraction_confidence=1.0,
    )
    for field in ("duration", "start_date", "end_date", "organizer", "mode", "location", "summary"):
        record_origin(row, field, details.url)
    for field in ("eligibility", "target_level"):
        record_origin(row, field, application.url)
    for field in ("deadline", "application_link"):
        record_origin(row, field, root.url)
    record_origin(row, "funding", support.url)
    row.evidence_excerpts["funding_scope"] = award[1]
    return row
