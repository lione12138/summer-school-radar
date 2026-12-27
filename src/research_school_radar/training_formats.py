"""Recognize a registered field course or a named, mentored undergraduate cohort."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from .date_extraction import _NAMED_DATE, _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date
from .edition_links import _usable
from .fee_extraction import _labelled_prices
from .models import Page, ProgrammeSession
from .programme_scope import ACADEMIC_HOST_RE
from .utils import clean_space


def training_format(page: Page, soup: BeautifulSoup) -> dict:
    """Only the unique visible call on the registered academic landing page."""
    if (page.url != page.source.url or not ACADEMIC_HOST_RE.search(urlsplit(page.url).hostname or "")
            or len(soup.select("main")) != 1 or len(soup.select("main h1")) != 1 or _jsonld_events(page.html)):
        return {}
    main = soup.main
    title = clean_space(main.h1.get_text(" "))
    body = clean_space(main.get_text(" "))
    if body not in page.text or re.search(
        r"\b(?:cancelled|canceled|closed|postponed|withdrawn|wait[- ]?list\w*|sold out|online|"
        r"remote(?:ly)?|virtual(?:ly)?|hybrid|high school|secondary school)\b", page.text, re.I,
    ):
        return {}
    if re.search(r"\b(?:archaeology|archaeological) excavation program(?:me)?\b", title, re.I):
        return _field_sessions(page, main, title, body)
    return _mentored_cohort(page, title, body)


def _field_sessions(page, main, title, body):
    # Two explicit teaching blocks sharing one cutoff. Pricing both options
    # establishes that these are selectable sessions, not a continuous course.
    rows = [clean_space(li.get_text(" ")) for li in main.select("li")]
    periods = [s for s in rows if re.match(r"^(?:first|second) session [-–:]", s, re.I)]
    fees = [s for s in rows if "per participant for" in s.lower()]
    if (len(periods) != 2 or len(fees) != 2 or " ".join(periods) not in body or " ".join(fees) not in body
            or len(re.findall(r"\bsessions?\b", body, re.I)) != 4
            or len(re.findall(r"\bdeadline\b", page.text, re.I)) != 1
            or re.search(r"\b(?:required payment|additional (?:fee|charge)|supplement|scholarship|grant|"
                         r"funding|subject to change|tentative|provisional)\b", body, re.I)):
        return {}
    fee = " ".join(fees)
    if not _labelled_prices(fee) or re.search(r"(?:[$£€]|\b(?:USD|EUR|GBP))\s*\d", body.replace(fee, "")):
        return {}
    sessions = []
    for label, row in zip(("First session", "Second session"), periods):
        matches = _date_ranges(row)
        if (len(matches) != 1 or not re.fullmatch(
                rf"{label} [-–:] {re.escape(matches[0][2])}", row, re.I)):
            return {}
        start, end, _ = matches[0]
        if start.year != end.year or not 0 < (end - start).days <= 60:
            return {}
        sessions.append(ProgrammeSession(label, start, end))
    first, second = sessions
    cutoffs = _all_deadlines(body, first.start_date)
    if (first.end_date >= second.start_date or first.start_date.year != second.start_date.year
            or len(cutoffs) != 1 or cutoffs[0][0] > first.start_date
            or not re.match(rf"Application Deadline For Summer {first.start_date.year}:", cutoffs[0][1], re.I)
            or _date_ranges(body.replace(" ".join(periods), ""))):
        return {}
    urls = {a["href"] for a in main.select("a[href]") if re.fullmatch(
        r"Apply (?:Here|Now)>*", clean_space(a.get_text(" ")), re.I)}
    if len(urls) != 1 or not _usable(next(iter(urls))):
        return {}
    fieldwork = re.search(r"\bThe [^.]{2,65} course offers hands-on training in [^.]{10,170}field archaeology[^.]*\.", body)
    attendance = re.search(r"\b[^.?!]{1,115}participants [^.!?]{1,50}their on-site work[^.!?]{1,140}\.", body)
    organizer = re.search(r"\bDepartment of Archaeology at ([^,.]{2,90}University[^,.]{0,60}), students gain\b", body)
    location = re.search(r"\b([A-Z][\w'-]+): [^.]{5,130}archaeological sites in ([^.]{2,46}), dating from\b", body)
    audience = re.search(r"\bThe [^.]{2,85} welcomes [^.]{5,190}students [^.]{5,140}\. "
                         r"No prior experience is required [^.]{10,170}\.", body)
    costs = re.search(re.escape(fee) + r" [^?]{10,440}?\bweekend accommodation and meals are not included\s*\.", body)
    if not (fieldwork and organizer and location and audience and costs and attendance):
        return {}
    return dict(programme_confirmed=True, title=title, organizer=organizer[1], topic_text=body,
                mode="in-person", mode_evidence=attendance[0], location=f"{location[1]}, {location[2]}", eligibility=audience[0],
                sessions=sessions, deadline=cutoffs[0][0], deadline_evidence=cutoffs[0][1],
                application_link=urls.pop(), fee=fee, fee_evidence=costs[0],
                funding_type=[], funding_available=None, funding_evidence="", funding_scope="")


def _mentored_cohort(page, title, body):
    """A decision reply date following a real application date is not an extension."""
    heading = re.fullmatch(r"([A-Z]{3,12}) (20\d\d)", title)
    name = re.fullmatch(rf"{re.escape(title)} \| (Summer Undergraduate [\w -]{{2,40}} Research at ([\w -]+))", page.title)
    ranges = _date_ranges(page.text)
    if not (heading and name and len(ranges) == 1 and name[1] in page.text
            and re.search(r"\bMentors?: [A-Z]", body) and re.search(r"\bproject\b", body, re.I)):
        return {}
    start, end, span = ranges[0]
    place = re.search(rf"\b{re.escape(title)}: {re.escape(span)} at ({re.escape(name[2])} University in "
                      r"[\w -]+, [A-Z]{2})\b", body)
    notices = re.findall(rf"\bApplications for {re.escape(title)} (will open soon|are (?:now )?open)\b", body, re.I)
    cutoffs = list(re.finditer(rf"\bThe due date for applications is ({_NAMED_DATE})\b", body, re.I))
    replies = re.findall(rf"\baccept or decline our invitations by the national REU deadline of ({_NAMED_DATE})", body)
    entry = re.search(rf"\bThe {heading[1]} program is open to [^.]{{0,156}}undergraduate students\. "
                      r"We are not able to support [^.]{2,90}international students\.", body)
    if (not place or not entry or len(notices) != 1 or len(cutoffs) != 1 or len(replies) != 1
            or start.year != end.year or str(start.year) != heading[2]
            or len(re.findall(r"\bdeadline\b", page.text, re.I)) != 1):
        return {}
    cutoff = _safe_parse_date(cutoffs[0][1])
    reply = _safe_parse_date(replies[0])
    if not cutoff or not reply or not cutoff < reply <= start:
        return {}
    result = dict(programme_confirmed=True, registered_cohort=True, title=page.title,
                  mode="in-person", mode_evidence=place[0], location=place[1], organizer=f"{name[2]} University",
                  eligibility=entry[0], deadline=cutoff, deadline_evidence=cutoffs[0][0])
    if notices[0].casefold() == "will open soon":
        result["deadline_status"] = "not_open"
    return result
