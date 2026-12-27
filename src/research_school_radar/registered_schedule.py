"""Recognize a single school with two teaching weeks and two admission rounds."""
from __future__ import annotations

from datetime import date, timedelta
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .date_extraction import _all_deadlines, _date_ranges, _NAMED_DATE, _safe_parse_date, _WEEKDAY
from .edition_links import _usable
from .models import Page
from .utils import clean_space


_AMBIGUOUS = re.compile(
    r"\b(?:one week|either week|single week|per week|week [12] only|choose|optional|separately|"
    r"alternative dates|part[- ]time|tracks|track [a-z0-9]|cohorts?|session [12]|online|virtual|hybrid|remote|"
    r"cancelled|canceled|postponed|registration closed|fully booked|waiting list|sold out|"
    r"grants? (?:cancelled|unavailable|exhausted)|no (?:accommodation )?grants?|not available|"
    r"free registration|only (?:week|the first|the second)|(?:first|second) (?:week|call|round) only|"
    r"(?:attend|select|register for|apply to|registration for) (?:only )?(?:week [12]|the (?:first|second) week)|"
    r"applications? (?:are |have )?(?:closed|not open)|venue (?:TBC|to be confirmed))\b", re.I,
)
_ROUND = re.compile(
    rf"(First|Second) call Application deadline ({_NAMED_DATE}) Decision ({_NAMED_DATE}) "
    rf"Registration and payment deadline ({_NAMED_DATE})\b",
)


def _weeks(headings: list[str], text: str, start: date, end: date) -> bool:
    """Every day heading, week boundary and event date must describe one timetable."""
    if start.weekday() != 0 or (end - start).days != 11:
        return False
    periods = [(start, start + timedelta(days=4)), (start + timedelta(days=7), end)]
    if sorted((a, b) for a, b, _ in _date_ranges(text)) != sorted([*periods, (start, end)]):
        return False
    schedule = headings[headings.index("Schedule")+1:headings.index("Registration")]
    if len(schedule) != 12 or any(h not in text for h in schedule):
        return False
    for i, period in enumerate(periods):
        week, *days = schedule[6*i:6*(i+1)]
        match = re.fullmatch(rf"Week {i+1} [·:–-] (.+)", week)
        if not match or _date_ranges(match[1]) != [(*period, match[1])]:
            return False
        for offset, heading in enumerate(days):
            expected = period[0] + timedelta(days=offset)
            label = re.fullmatch(rf"({_WEEKDAY}),? ({_NAMED_DATE})", heading)
            if not label or label[1] != expected.strftime("%A") or _safe_parse_date(label[2]) != expected:
                return False
    return True


def _registration(text: str, start: date) -> dict:
    """Keep application, decision and payment milestones distinct for a common intake."""
    calls = list(_ROUND.finditer(text))
    if ([m[1] for m in calls] != ["First", "Second"] or calls[0].end() + 1 != calls[1].start()
            or "There are two calls for applications" not in text
            or len(re.findall(r"\bapplication deadline\b", text, re.I)) != 2):
        return {}
    dates = [_safe_parse_date(raw) for m in calls for raw in m.groups()[1:]]
    if (not all(dates) or not all(a < b for a, b in zip(dates, [*dates[1:], start]))
            or [d for d, _ in _all_deadlines(text)] != dates[::3]):
        return {}
    # A separate numeric registration date, when present, belongs to the
    # last payment deadline. Do not infer a third application round from it.
    numeric = list(re.finditer(r"\bRegistration deadline (\d{1,2}) */ *(\d{1,2}) */ *(20\d\d)\b", text, re.I))
    if len(re.findall(r"\bdeadline\b", text, re.I)) != len(numeric) + 4:
        return {}
    for m in numeric:
        if tuple(map(int, m.groups())) != (dates[-1].day, dates[-1].month, dates[-1].year):
            return {}
    fee = re.search(r"\bRegistration fee €([1-9]\d{0,4})\b(?![.,]\d)", text)
    included = re.search(r"\bRegistration covers participation in all school activities\b[^.]{0,175}\.", text)
    if (not fee or not included or len(re.findall(r"€|£|\$|\b(?:EUR|CHF|USD|GBP)\b", text, re.I)) != 1
            or len(re.findall(r"\bfees?\b", text, re.I)) != 1):
        return {}
    grant = re.search(
        r"\bAccommodation grants [^.]{1,155}\boffers grants to cover the accommodation during the activity\. "
        r"You can request one in the application form[^.]{0,45}\. "
        r"Resolutions for accommodation grants will be included in the decisions\.", text,
    )
    if (not grant or "Accommodation grants Request one when you apply" not in text
            or re.search(r"\b(?:not|never|no longer|previous|previously|last year)\b", grant[0], re.I)):
        return {}
    return dict(deadline=dates[3], deadline_evidence=text[calls[0].start():calls[-1].end()],
                fee=f"{fee[0]}. {included[0]}", fee_evidence=fee[0], fee_eur=float(fee[1]),
                funding_available=True, funding_type=["accommodation grant"], funding_evidence=grant[0],
                funding_scope="Conditional accommodation grant on request with the application.")


def resolved_schedule(page: Page) -> dict:
    """A registered school must prove its whole period independently of the weekly headings."""
    text = page.text
    if (not page.source.programme_key or page.source.layer == "discovery" or page.stale_if_error
            or page.source.url != page.url or not page.html or "Week 1" not in text or _AMBIGUOUS.search(text)):
        return {}
    doc = BeautifulSoup(page.html, "html.parser")
    for node in doc.select("nav, aside, footer, script, style, [hidden], [aria-hidden=true]"):
        node.decompose()
    headings = [clean_space(node.get_text(" ")) for node in doc.select("h1,h2,h3,h4")]
    titles = [h for h in headings if re.fullmatch(r".{2,90}\bSummer School 20\d\d", h)]
    if len(titles) != 1 or headings.count("Schedule") != 1 or headings.count("Registration") != 1:
        return {}
    title = titles[0]
    main = re.search(
        rf"{re.escape(title)} (?:Sign in )?[^.;]{{0,45}}From ({_NAMED_DATE}) to ({_NAMED_DATE}) "
        r"Venue: Auditorium - (.{3,95}?) Places are limited", text,
    )
    if not main:
        return {}
    start, end = map(_safe_parse_date, main.groups()[:2])
    if not start or not end or str(start.year) != title[-4:] or not _weeks(headings, text, start, end):
        return {}
    site = re.search(rf"\bThe school takes place at the ({re.escape(main[3])}[^.;]{{0,90}})\.", text)
    registration = _registration(text, start)
    if (not site or text.count("The school takes place") != 1 or not registration
            or not page.source.name.startswith(main[3] + " ")):
        return {}
    visible = clean_space(doc.get_text(" "))
    if (main[0] not in visible or site[0] not in visible
            or any(v not in visible for k, v in registration.items() if k.endswith("_evidence"))):
        return {}
    apply = [a for a in doc.select("a[href]") if clean_space(a.get_text(" ")).casefold() in {"apply", "apply now"}]
    if len(apply) != 1 or not apply[0].find_parent("li"):
        return {}
    instructions = clean_space(apply[0].find_parent("li").get_text(" "))
    try:
        link = urljoin(page.url, apply[0]["href"])
    except ValueError:
        return {}
    if (instructions not in text or "Submit your application through the application form" not in instructions
            or "colloquium" in instructions.casefold() or not _usable(link)
            or not urlsplit(link).path.strip("/") or not re.search(r"\.[a-z]{2,}$", urlsplit(link).hostname or "")):
        return {}
    intro = re.search(r"\bThis summer school will provide [^.]{20,330}\. "
                      r"(The programme is aimed [^.]{15,300}\.)", text)
    if not intro:
        return {}
    summary = intro[0]
    if "colloquium" in text.lower():
        if (not re.search(r"\bAttending the colloquium \(open for everybody\) is free but registration is compulsory\b", text)
                or not re.search(r"Registration for the col\.?loquium is not necessary for those participating "
                                 r"at [^.]{1,55} School\. They will be added to the attendance list\.", text)):
            return {}
        summary += (" The free public colloquium has a separate registration form. "
                    "School participants are automatically included.")
    return dict(title=title, organizer=main[3], start_date=start, end_date=end, labelled_period=True,
                duration_evidence=f"From {main[1]} to {main[2]}", mode="in-person", mode_evidence=site[0],
                location=site[1], application_link=link, summary=summary, eligibility=intro[1],
                topic_text=summary, **registration)
