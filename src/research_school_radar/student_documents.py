"""Corroborate an undergraduate call against its own linked calendar and application.

The registry and _documented_intake check document ownership. Here the
visible programme links, heading, application clock and schedule must agree.
"""
from __future__ import annotations

from datetime import date
import re
from urllib.parse import urlsplit

from .applicant_evidence import SCOPE, scope_origin
from .date_extraction import (
    _MONTH_NAME, _NAMED_DATE, _RANGE_DAY, _WEEKDAY, _WEEKDAYS, _all_deadlines,
    _date_ranges, _jsonld_events, _safe_parse_date,
)
from .edition_links import _links, visible_programme_html
from .evidence import record_origin
from .extract import _applications_closed, _applications_not_open, _deadline_status, _region_priority
from .financial_evidence import PACKAGE_CONFLICT
from .models import Candidate, Page
from .parse import is_excluded_programme
from .stipend_terms import PAID_HOUSING, STUDENT_ALLOWANCE
from .topic_taxonomy import classify_topics
from .utils import clean_space

_STOP = re.compile(
    r"\b(?:cancelled|canceled|postponed|withdrawn|closed|deadline (?:changed|extended)|"
    r"priority deadline|early[- ]bird|no longer(?! be enrolled as undergraduates)|fully booked|archived?|tentative|"
    r"remote(?:ly)?|hybrid|virtual(?:ly)?|online[- ](?:only|attendance|option)|"
    r"(?:entirely|fully|held|conducted|delivered) online|fees?|tuition|"
    r"unpaid|not (?:paid|guaranteed|funded|available)|subject to funding)\b", re.I,
)
# A yearless clock needs two identical, separately dated declarations.
_CLOCK = r"(?:(?:0?[1-9]|1[0-2]):[0-5]\d [ap]\.?m\.? [A-Z]{2,5}|(?:[01]?\d|2[0-3]):[0-5]\d \([A-Z]{2,5}\))"
_CUTOFF = re.compile(
    rf"\b(?:We are accepting applications through|The deadline for submitting the applications is) "
    rf"(?P<stamp>(?P<weekday>{_WEEKDAY}), (?P<day>{_NAMED_DATE}|{_MONTH_NAME} {_RANGE_DAY}) "
    rf"(?:at|by) {_CLOCK})(?=[.!]|$)"
)


def _submission(call: str, faq: str, start: date) -> tuple[date, str] | None:
    matches = list(_CUTOFF.finditer(call))
    if len(matches) != 1:
        return None
    match = matches[0]
    label = match["day"]
    quote = match[0]
    if not re.search(r"\b20\d\d\b", label):
        edition = f"Summer {start.year} program"
        intro = f"Apply now for the {edition}. "
        if (not call[:match.start()].endswith(intro)
                or f"The deadline to apply for the {edition} will be {match['stamp']}." not in faq
                or faq.count("The deadline to apply") != 1):
            return None
        label += f", {start.year}"
        quote = intro + quote
    due = _safe_parse_date(label)
    if (not due or due >= start or _WEEKDAYS[due.weekday()] != match["weekday"].lower()
            or any(d != due for d, _ in _all_deadlines(call, start) + _all_deadlines(faq, start))):
        return None
    return due, quote


def _documents(root: Page, application: Page, details: Page, support: Page | None) -> list[str] | None:
    links = {url for url, name in _links(root) if name}
    prefix = urlsplit(root.url).path.rstrip("/") + "/"
    institution = root.title.rpartition(" | ")[2]
    if not institution or " | " not in root.title:
        return None
    texts = []
    roles = [(root, None), (application, r"application|how to apply"),
             (details, r"(?:eligibility & duration & )?faq|programme")]
    if support:
        roles.append((support, r"pay(?: & accommodation)?|support"))
    for page, label in roles:
        if page is not root and (page.url not in links or not urlsplit(page.url).path.startswith(prefix)
                                 or not re.fullmatch(label, page.title.partition(" | ")[0], re.I)
                                 or not page.title.endswith(" | " + institution)):
            return None
        soup = visible_programme_html(page)
        if len(soup.select("main")) != 1 or _jsonld_events(page.html):
            return None
        body = clean_space(soup.main.get_text(" "))
        visible = clean_space(soup.get_text(" "))
        # Only the prospective student's question is about future positions.
        scope = body.replace("before applying for PhD positions?", "")
        if (not body or body not in page.text or is_excluded_programme(scope) or _STOP.search(body)
                or re.search(r"\b(?:applications?|admissions?|registration) (?:are |is )?(?:now )?closed\b", visible, re.I)
                or PACKAGE_CONFLICT.search(visible) or (page is not application and _CUTOFF.search(visible))
                or _applications_closed(visible) or _applications_not_open(visible)):
            return None
        texts.append(body)
    return texts


def _residential(title: str, home: str, faq: str) -> dict | None:
    stay = PAID_HOUSING.search(faq)
    pay = re.search(r"(?:^|Yes, )(" + re.escape(STUDENT_ALLOWANCE) + ")", faq)
    intro = re.search(r"\bThis Research Experience for Undergraduates in [^.]{3,90} is an opportunity for "
                      r"undergraduate students to spend a summer with us at ([A-Z][\w -]+ University in [\w -]+)\.", home)
    audience = re.search(r"\bYou are currently an undergraduate student .{20,630}?"
                         r"if you are on a student visa.{0,180}?before the program starts\.", faq, re.I)
    if (not all((stay, pay, intro, audience)) or title not in faq
            or re.search(r"\b(?:high|secondary) school\b", home.replace(
                "high school students and foreign nationals studying at non-U.S. institutions are not eligible", ""), re.I)
            or "research projects" not in home.lower() or "not eligible" not in audience[0]
            or "will graduate" not in audience[0] or "at least 18" not in audience[0]):
        return None
    return dict(mode_evidence=stay[0], location=intro[1], summary=intro[0],
                eligibility=audience[0], funding_evidence=pay[1],
                funding_type=["stipend", "housing", "travel support", "meal support"])


def _supervised(title: str, home: str, call: str, faq: str, pay: str, days: int) -> dict | None:
    intro = re.search(rf"\bThe ([A-Z][\w -]{{4,52}})[’']s {re.escape(title)} .{{8,130}}?undergraduate "
                      r"[^.]{1,120}research experience [^.]{0,95}projects supervised by [^.]{4,85}\.", home)
    stay = re.search(r"\bIt is expected that the internships will (?:normally )?be carried out in person "
                     r"at the Institute\.", home)
    scope = re.search(r"\bYou will be required to prove [^.]{2,170}right to work [^.]{3,140}\.", call)
    audience = re.search(r"\bThe internships are targeted at students: .{20,430}?(?= Duration )", faq)
    salary = re.search(r"\bThe successful candidates will be paid a National Living Wage, plus holiday pay "
                       r"for the (\d+)-week duration of the projects\.", pay)
    if (not all((intro, stay, scope, audience, salary)) or title.lower() not in faq.lower()
            or "is now open!" not in home or "UK University" not in audience[0] or "integrated masters" not in audience[0]
            or f"full {salary[1]}-week period:" not in faq or not 7 * int(salary[1]) - 2 <= days <= 7 * int(salary[1])
            or re.search(r"\b20\d\d\b", pay) or "via this online form" not in call):
        return None
    return dict(mode_evidence=stay[0], location=intro[1], summary=intro[0], eligibility=audience[0],
                funding_evidence=salary[0], funding_type=["salary"], work=scope[0])


def student_intake(root: Page, application: Page, details: Page, support: Page | None,
                   profile: dict) -> Candidate | None:
    texts = _documents(root, application, details, support)
    if not texts:
        return None
    home, call, faq, *extra = texts
    title = root.title.partition(" | ")[0]
    periods = _date_ranges(faq)
    if (len(periods) != 1 or not home.startswith(title) or _date_ranges(call)
            or _all_deadlines(home) or (extra and (_date_ranges(extra[0]) or _all_deadlines(extra[0])))
            or _date_ranges(home) != ([] if support else periods)):
        return None
    start, end, schedule = periods[0]
    days = (end - start).days + 1
    cutoff = _submission(call, faq, start)
    if (not cutoff or start.year != end.year or not 7 <= days <= 98
            or set(re.findall(r"\b20\d\d\b", call)) != {str(start.year)}):
        return None
    if support:
        facts = _supervised(title, home, call, faq, extra[0], days)
    else:
        facts = _residential(title, home, faq)
    if not facts or facts["summary"] not in root.text:
        return None
    work = facts.pop("work", "")
    if work and (name := f"{facts['location']}’s {title}") in home:
        title = name
    topics = classify_topics(title, home, profile.get("preferred_topics", []))
    row = Candidate(
        **facts, title=title, organizer=root.source.name, type="summer_research_programme",
        source_layer=root.source.layer, registry_id=root.source.source_id, programme_key=root.source.programme_key,
        region_priority=_region_priority(root.source.region, profile), source_url=root.url, application_link=application.url,
        mode="in-person", start_date=start, end_date=end, duration_days=days, duration_evidence=schedule,
        deadline=cutoff[0], deadline_evidence=cutoff[1], deadline_status=_deadline_status(cutoff[0]),
        target_level="undergraduate", fee="", fee_eur=None, funding_available=True,
        topic_keywords=topics.primary + topics.secondary, primary_topics=topics.primary,
        secondary_topics=topics.secondary, topic_evidence=topics.evidence, recommendation_reason="", risk_points="",
    )
    for field in ("duration", "start_date", "end_date", "eligibility", "target_level"):
        record_origin(row, field, details.url)
    record_origin(row, "mode", root.url if support else details.url)
    record_origin(row, "funding", (support or details).url)
    record_origin(row, "deadline", application.url)
    row.evidence_excerpts["location"] = row.summary
    if work:
        row.evidence_excerpts[SCOPE] = work
        record_origin(row, SCOPE, application.url)
        if not scope_origin(row):
            return None
    return row
