"""Resolve missing dates only from a named, supervised placement and its own student call."""
from __future__ import annotations

from dataclasses import replace
from datetime import date
import re

from .date_extraction import _all_deadlines, _date_ranges, _jsonld_events, _MONTH_NAME, _NAMED_DATE, _safe_parse_date
from .edition_links import _usable, registered_single_page, visible_programme_html
from .models import Candidate, Page
from .research_intake import _EXCLUDED
from .stipend_terms import COMPLETION_ALLOWANCE, HOUSING_SUPPORT, NSF_AUDIENCE, STIPEND_MINIMUM
from .urls import safe_external_url
from .utils import clean_space


_DAY = rf"{_MONTH_NAME} \d{{1,2}}"
_CALL = re.compile(
    rf"(?P<window>Applications for the summer (?P<year>20\d\d) REU program will open on (?P<opens>{_DAY}) "
    rf"and will be due on (?P<due>{_NAMED_DATE})\.) The first round of selected students will be notified "
    rf"on (?P<first>{_NAMED_DATE}) and have \d+ weeks to respond\. If needed, a second round of selection "
    rf"notifications will be sent on (?P<second>{_NAMED_DATE})\."
)
_CONFLICT = re.compile(
    r"\b(?:must (?:cover|pay|fund)|responsible for|(?:self|participant)[- ]paid|own (?:expense|travel|housing)|"
    r"not (?:available|guaranteed|accepting)|only (?:some|selected)|withdrawn|part[- ]time|"
    r"(?:program(?:me)?|placement|research) (?:dates|(?:will )?(?:begins?|ends?|starts?|runs?))|"
    r"waitlist(?:ed)?|on hold|pending approval|prior year|last year|apply (?:no later than|on or before)|"
    r"changed to|new dates?|previous|tentatively|exception|suspended)\b", re.I,
)
_RESEARCH = re.compile(
    rf"This (\d{{1,2}})-week undergrad research program, running from ({_DAY})\s*[-–]\s*({_DAY}) "
    r"at the (University of [\w -]{2,55}), gives you the chance to perform research\b"
)
_SECOND_CALL = re.compile(
    r"\b(?:deadline|applications? (?:portal |window |period )?(?:(?:are|will|now|have|be) )*"
    r"(?:clos\w+|due|open\w+|suspended|ended)|apply (?:before|by)|not accepting|no longer|"
    r"optional|previously|flexible|tentative|subject to|no funding|unpaid|fees?|tuition|at your expense|"
    r"not (?:included|covered|offered|provided|guaranteed)|must pay|costs?|alternative dates|"
    r"room and board|financial support|self[- ]funded|online|stipends?|funding)\b|[$€£]", re.I,
)


def _text(node) -> str:
    return clean_space(node.get_text(" "))


def _actions(main, *labels: str) -> str:
    actions = [a for a in main.select("a[href]") if _text(a).lower() in labels]
    if (tuple(_text(a).lower() for a in actions) != labels or any(
            a.has_attr("disabled") or a.get("aria-disabled") == "true"
            or a.find_parent(attrs={"aria-disabled": "true"}) for a in actions)):
        return ""
    urls = {a["href"].strip() for a in actions}
    return urls.pop() if len(urls) == 1 else ""


def _period(first: str, last: str, year: int, count: str, due: date | None) -> dict:
    start, end = (_safe_parse_date(f"{value}, {year}") for value in (first, last))
    if (not start or not end or not due or due.year != year or not due < start <= end
            or not 3 <= int(count) <= 16 or abs((end - start).days + 1 - 7 * int(count)) > 2):
        return {}
    return dict(start_date=start, end_date=end, deadline=due)


def _university(main, text: str, page: Page, prior: Candidate) -> dict:
    """Future notification dates must be after the student cutoff, before the placement."""
    from .extract import _applications_closed, _applications_not_open, _deadline_status

    spans = [m for p in main.select("p") if (m := _RESEARCH.match(_text(p)))]
    calls = [m for p in main.select("p") if (m := _CALL.fullmatch(_text(p)))]
    # The opening notice is resolved below using its absolute date. Future
    # selection emails no longer mark a call closed. Leave real closures alone.
    if len(spans) != 1 or len(calls) != 1 or prior.deadline_status != "not_open":
        return {}
    span, call = spans[0], calls[0]
    host = span[4]
    year = int(call["year"])
    due, first, second = map(_safe_parse_date, (call["due"], call["first"], call["second"]))
    dates = _period(span[2], span[3], year, span[1], due)
    opening = _safe_parse_date(f"{call['opens']}, {year-1}")
    if (not dates or not first or not second or not opening or not 0 < (due - opening).days <= 120
            or not due < first < second < dates["start_date"] or text.count(call[0]) != 1):
        return {}
    # Do not remove any other closure, pending notice or selection result.
    rest = page.text.replace(call[0], "", 1)
    if _applications_closed(rest) or _applications_not_open(rest):
        return {}
    mentor = re.search(r"Focused mentorship with a ([A-Z]{2,10}) faculty member who works closely "
                       r"with participants to help them progress\.", text)
    site = re.search(r"You'll also receive hands-on training in [^.]{5,100} in a cleanroom environment[^.]{0,120}\.", text)
    offer = COMPLETION_ALLOWANCE.search(text)
    audience = re.search(r"Eligibility (Must be enrolled in an undergraduate degree program [^.]{10,180}\. "
                         + re.escape(NSF_AUDIENCE) + r".{0,240}?) Application Requirements\b", text)
    if (not mentor or not site or not offer or not audience or not prior.eligibility
            or prior.eligibility not in audience[1] or mentor[1] != offer["campus"]
            or mentor[1] != "".join(word[0] for word in host.split() if word[0].isupper())
            or prior.organizer != host or page.source.name != f"{host} {prior.title}"
            or f"{prior.title} {span[0]}" not in text or f"How to Apply {call[0]} Apply Now" not in text
            or f"Apply Now Participant Resources {offer[0]}" not in text
            or prior.funding_evidence != "Apply Now Participant Resources " + offer[0].split(". ", 1)[0] + "."
            or "We'll work with you to find a mentor and project that fits you." not in text):
        return {}
    target = _actions(main, "apply now", "online application")
    if (not re.fullmatch(r"https://forms\.gle/[a-zA-Z0-9]{10,40}", target)
            or len([a for a in main.select("a[href]") if re.search(
                r"\b(?:apply|application|registration)\b", _text(a), re.I)]) != 2):
        return {}
    extra = rest.replace(offer[0], "", 1).replace(NSF_AUDIENCE, "", 1)
    extra = re.sub(r"Mentors will receive a \$[\d,]+ stipend for purchasing materials and supplies "
                   r"that are necessary for the research project\.", "", extra, count=1)
    extra = extra.replace("online application", "", 1).replace("industry is structured", "").replace("in the industry.", "")
    if (_EXCLUDED.search(extra) or _SECOND_CALL.search(extra)
            or _CONFLICT.search(extra.replace("No previous research", ""))
            or re.search(r"\b20\d\d\b", text.replace(call[0], ""))
            or any(int(y) != year for y in re.findall(r"\b20\d\d\b", page.title + " " + page.url))
            or len(re.findall(r"\b\d+-week\b", text)) != 1):
        return {}
    return dict(dates, title=prior.title, organizer=host, location=host, eligibility=audience[1],
                deadline_status=_deadline_status(due), deadline_evidence=call["window"], application_link=target,
                application_opens=opening, opening_evidence=call["window"], duration_evidence=span[0],
                supervised_project_evidence=mentor[0], summary=site[0], mode="in-person", mode_evidence=site[0],
                funding_type=["stipend", "housing", "travel support"], funding_scope=NSF_AUDIENCE,
                funding_evidence=offer[0])


def _table(main, text: str, page: Page, prior: Candidate) -> dict:
    """Verify a single row against its caption and a repeated, named application notice."""
    tables = [t for t in main.select("table") if "Contact:" not in _text(t)
              or re.search(r"\b(?:20\d\d|deadline|dates?|application)\b", _text(t), re.I)]
    if len(tables) != 1 or len(tables[0].select("caption")) != 1 or prior.deadline_status != "not_open":
        return {}
    table, = tables
    caption = re.fullmatch(r"(20\d\d) Program Dates", _text(table.caption))
    rows = [[_text(td) for td in row.find_all(["td", "th"], recursive=False)] for row in table.select("tr")]
    if (not caption or len(rows) != 2 or rows[0] != ["Program", "Program Dates", "Application Opens", "Application Closes"]
            or len(rows[1]) != 4 or table.select("[rowspan],[colspan]")):
        return {}
    name, period, opening, close = rows[1]
    year = int(caption[1])
    span = re.fullmatch(rf"({_DAY}) [-–] ({_DAY})", period)
    duration = re.search(r"Benefits: Length: (\d{1,2}) weeks ", text)
    due = _safe_parse_date(close) if re.fullmatch(_NAMED_DATE, close) else None
    if (not span or not duration or not name.endswith(" Scholars") or prior.title != name + " Program"
            or not page.source.name.endswith(f" {name} Summer Research Program")
            or opening != f"late December {year-1}" or not (dates := _period(*span.groups(), year, duration[1], due))):
        return {}
    host = page.source.name.removesuffix(f" {name} Summer Research Program")
    notice = re.search(rf"The application period for Summer {year} {re.escape(name)} will open in {opening}! "
                       rf"T ?he deadline to apply is ({_MONTH_NAME} \d{{1,2}}(?:st|nd|rd|th)? ?, {year})"
                       r" ?, (?:1[0-2]|[1-9]):[0-5]\d [AP]M\.", text)
    award = HOUSING_SUPPORT.search(text)
    task = re.search(r"Devote at least \d{1,2} hours a week to a research project that is supervised by a faculty mentor", text)
    audience = re.search(r"Eligibility (Full-time " + re.escape(host)
                         + r" undergraduate students .{30,600}?) Faculty Research Mentor\b", text)
    target = _actions(main, "apply here")
    if (not notice or _safe_parse_date(notice[1]) != due or text.count("deadline") != 1
            or not task or not audience or prior.eligibility not in audience[1] or not award
            or f"overseen by a {host} faculty member" not in text
            or f"{_text(table)} Benefits {duration[0]}{award[0]}" not in text
            or not re.fullmatch(r"https://[\w-]+\.academicworks\.com/opportunities/\d+", target)
            or _EXCLUDED.search(text.replace("research-focused industry", ""))
            or _SECOND_CALL.search(text.replace(notice[0], "", 1).replace(award[0], "", 1)
                                   .replace(_text(table), "", 1).replace("participated previously", "")
                                   .replace("Optional: If possible, attend the Mentor Orientation", ""))):
        return {}
    # Housing support, mentor meetings and an approximate opening month
    # cannot establish attendance or a precise application opening date.
    return dict(dates, title=page.source.name, organizer=host, deadline_evidence=notice[0],
                application_link=target, duration_evidence=_text(table), attendance_unconfirmed=True,
                eligibility=audience[1], summary=task[0], supervised_project_evidence=task[0],
                funding_type=["stipend", "housing"], funding_scope=award[0], funding_evidence=award[0])


def _institute(main, text: str, page: Page) -> dict:
    """Keep a duplicated US application window for review when matriculation years conflict."""
    from .extract import _applications_closed, _deadline_status
    from .research_dates import _us_date

    headings = [_text(h) for h in main.select("h1,h2")]
    if (len(headings) < 8 or not page.source.name.endswith(" " + headings[0])
            or headings[3:7] != ["APPLY HERE!", "Description of the Program",
                                 "Who is eligible to apply?", "How do I apply?"]):
        return {}
    numeric = r"(\d{1,2}/\d{1,2}/20\d\d)"
    period = re.fullmatch(rf"(20\d\d) ([A-Z]+) program dates: {numeric} - {numeric}", headings[1])
    window = re.fullmatch(rf"The application will open from {numeric} to {numeric}", headings[2])
    if not period or not window or headings[7] != f"Application will open from {window[1]} to {window[2]} - APPLY HERE!":
        return {}
    text = text[text.index(headings[1]):]
    intro = re.search(rf"The {re.escape(headings[0])} \({period[2]}\) is an? (\d+)-week intensive summer program\b", text)
    end, due = _us_date(period[4]), _us_date(window[2])
    if (not intro or not end or not due or not end.year == due.year == int(period[1])
            or _applications_closed(page.text)):
        return {}
    # Each right endpoint independently fixes US order. Also demand a
    # consistent programme length and a single short application window.
    try:
        start, opening = (date(y, m, d) for m, d, y in
                          (map(int, value.split("/")) for value in (period[3], window[1])))
    except ValueError:
        return {}
    if (start.year != end.year or not opening < due < start < end or (due - opening).days > 150
            or not 3 <= int(intro[1]) <= 16 or abs((end - start).days + 1 - 7 * int(intro[1])) > 2):
        return {}
    task = re.search(r"Participants will receive hands-on research training and mentored research experiences "
                     r"at [^.]{10,200}\.", text)
    site = re.search(r"The program will take place at [^.]{10,100} campuses in ([\w -]{2,45}); [A-Z]{2}\.", text)
    eligibility = re.search(r"Who is eligible to apply\? (To apply to the .{80,750}?) How do I apply\?", text)
    award = [m for li in main.select("li") if (m := STIPEND_MINIMUM.fullmatch(_text(li)))]
    target = _actions(main, "apply here!", "apply here!")
    if (not task or not site or not eligibility or len(award) != 1
            or f"matriculate at their institution in the fall of {start.year-1}" not in text
            or f"in Fall {start.year}" not in eligibility[1] or f"full-time for {intro[1]} consecutive weeks" not in eligibility[1]
            or text.count("application will open") != 1 or text.count("program dates:") != 1
            or not safe_external_url(target)
            or not re.fullmatch(r"https://[\w.-]+\.edu/redcap/surveys/\?s=[A-Z0-9]+", target)):
        return {}
    return dict(title=headings[0], organizer=page.source.name.removesuffix(" " + headings[0]),
                start_date=start, end_date=end, deadline=due, deadline_status=_deadline_status(due),
                duration_evidence=period[0], application_opens=opening, opening_evidence=window[0],
                deadline_evidence=window[0], application_link=target, eligibility=eligibility[1],
                supervised_project_evidence=task[0], summary=task[0], mode="in-person", location=site[1],
                mode_evidence=site[0], funding_type=["stipend"], funding_evidence=award[0][0], funding_scope=award[0][0],
                source_conflicts=["Different matriculation years in the programme description and eligibility rules."])


def placement_calendar(page: Page, prior: Candidate | None) -> tuple[Page, dict] | None:
    if (page.source.region != "North America" or not registered_single_page(page)
            or not any(label in page.text for label in ("Program Dates Application Opens Application Closes",
                                                        "REU program will open on", "program dates:"))
            or not _usable(page.url) or _jsonld_events(page.html)
            or _date_ranges(page.text) or _all_deadlines(page.text)):
        return None
    doc = visible_programme_html(page)
    if len(doc.select("main")) != 1 or len(doc.select("h1")) != 1:
        return None
    main = doc.main
    text = _text(main)
    if text not in page.text:
        return None
    if not prior:
        fields = _institute(main, text, page)
    elif prior.application_link != page.url or prior.title != _text(doc.h1):
        return None
    elif page.source.name.endswith(" REU"):
        fields = _university(main, text, page, prior)
    else:
        fields = _table(main, text, page, prior)
    if not fields:
        return None
    fields.update(registered_cohort=True, programme_confirmed=True, funding_available=True, labelled_period=True)
    return replace(page, text=text), fields
