"""Separate teaching periods, optional events and admission rounds on registered calls."""
from __future__ import annotations

from datetime import date, timedelta
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .date_extraction import _all_deadlines, _date_ranges, _MONTH_NAME, _NAMED_DATE, _safe_parse_date, _WEEKDAY, _WEEKDAYS
from .edition_links import _usable
from .models import Page, ProgrammeSession
from .utils import clean_space


_TIME = r"(?:[01]?\d|2[0-3]):[0-5]\d"
_LOCAL_DATE = rf"\d{{1,2}}\.? {_MONTH_NAME} 20\d{{2}}"
_CALENDAR = (
    re.compile(rf"\bStart: (?P<start>{_LOCAL_DATE}), {_TIME} End(?:e)?: (?P<end>{_LOCAL_DATE}), {_TIME} "
               r"(?:Ort|Location): (?P<place>[^:;]{3,95}?) (?=Organi[sz]|Language:|Sprache:)", re.I),
    re.compile(rf"\bLocation: (?P<place>[^:;]{{3,95}}?) Date: {_TIME}, (?P<start>{_LOCAL_DATE}),? to "
               rf"{_TIME}, (?P<end>{_LOCAL_DATE}) Delivery: In-person\b", re.I),
    re.compile(r"\bWhen (?P<short>(\d{1,2})\. [–—-] (\d{1,2})\.(\d{1,2})\.(20\d\d)) "
               r"Where (?P<place>[^:;]{3,95}?) Registration fee\b", re.I),
)


def _calendar_period(entry: re.Match, soup: BeautifulSoup) -> tuple[date, date] | None:
    if short := entry.groupdict().get("short"):
        # The first day omits its month. Only corroborating machine-readable
        # endpoints can resolve ambiguous local notation or a month boundary.
        first, last, month, year = map(int, re.findall(r"\d+", short))
        try:
            start, end = date(year, month, first), date(year, month, last)
        except ValueError:
            return None
        pairs = {tuple(node["datetime"][:10] for node in tag.parent.select("time[datetime]"))
                 for tag in soup.select("time[datetime]")
                 if clean_space(tag.parent.get_text(" ")) == short}
        if pairs != {(start.isoformat(), end.isoformat())}:
            return None
    else:
        start, end = (_safe_parse_date(entry[n].replace(".", "")) for n in ("start", "end"))
        if not start or not end:
            return None
        for tag in soup.select("time[datetime]"):
            label = clean_space(tag.get_text(" "))
            if label and label in entry[0]:
                expected = start if label.startswith(entry["start"]) else end
                if not tag["datetime"].startswith(expected.isoformat()):
                    return None
    return start, end


def _school_admissions(page: Page, text: str, start: date) -> dict:
    calls = list(re.finditer(rf"\bApplications? deadline: ({_NAMED_DATE})", text, re.I))
    cutoff = _safe_parse_date(calls[0][1]) if len(calls) == 1 else None
    deadlines = _all_deadlines(text, start)
    result = {}
    if not calls:
        if len(deadlines) != 1:
            return {}
        cutoff, proof = deadlines[0]
    else:
        if not cutoff:
            return {}
        proof = calls[0][0]
        if any(d != cutoff for d, _ in deadlines):
            # Applicants and admitted participants use different forms.
            timeline = re.search(
                rf"\b(Application opens: ({_NAMED_DATE})) {re.escape(proof)} "
                rf"Notification of acceptance: by ({_NAMED_DATE}) Registration opens: ({_NAMED_DATE}) "
                rf"Registration deadline: ({_NAMED_DATE})", text, re.I,
            )
            if (not timeline or timeline[0] not in page.text
                    or len(re.findall(r"\bApplications? opens?:", text, re.I)) != 1):
                return {}
            opens, decision, register, pay = map(_safe_parse_date, timeline.groups()[1:])
            if (not all((opens, decision, register, pay)) or not opens < cutoff < decision <= register <= pay < start
                    or {d for d, _ in deadlines} != {cutoff, pay}):
                return {}
            result.update(application_opens=opens, opening_evidence=timeline[1])
    if cutoff >= start or proof not in page.text:
        return {}
    return dict(result, deadline=cutoff, deadline_evidence=proof)


def school_calendar(page: Page, soup: BeautifulSoup, text: str) -> dict:
    """Bind local event dates to one school heading, place and participant call."""
    if (not page.source.enabled or page.source.follow_links or not page.source.health_id or page.source.evidence_urls
            or page.source.layer != "1" or page.source.source_type != "research_training_provider"
            or page.url != page.source.url or len(headings := soup.select("h1")) != 1):
        return {}
    title = clean_space(headings[0].get_text(" "))
    if (not re.search(r"\b(?:summer|winter|spring|autumn) school\b", title, re.I)
            or title not in page.text or re.search(r"\b(?:online|hybrid|virtual|remote)\b", text, re.I)
            or re.search(r"\b(?:postponed|cancell?ed|tentative|waiting list|fully booked|waitlist|sold out|"
                         r"applications? (?:are |have |been |now )*closed)\b", page.text, re.I)):
        return {}
    entries = [m for pattern in _CALENDAR for m in pattern.finditer(text)]
    if len(entries) != 1 or entries[0][0] not in page.text:
        return {}
    entry = entries[0]
    if not (period := _calendar_period(entry, soup)):
        return {}
    start, end = period
    if (not 3 <= (end - start).days < 90 or start.year != end.year
            or any(int(y) != start.year for y in re.findall(r"\b20\d\d\b", title + " " + page.title))
            or re.search(r"\b(?:TBC|TBA)\b", entry["place"], re.I)):
        return {}
    if not (result := _school_admissions(page, text, start)):
        return {}
    result.update(title=title, start_date=start, end_date=end, duration_evidence=entry[0],
                  labelled_period=True, location=entry["place"].rstrip("."), mode_evidence=entry[0],
                  mode="in-person")
    if host := re.fullmatch(re.escape(title) + r" \| ([\w &-]+ University)", page.title):
        result["organizer"] = host[1]
    if host := re.search(r"Organisiert von: ([\w ,&-]{3,100}) Vortrag:", text):
        result["organizer"] = host[1]
    # Accordion pages often put payment instructions before the teaching description.
    info = [h for h in soup.select("h2, h3") if clean_space(h.get_text(" ")).casefold() == "school information"]
    if len(info) == 1 and (block := info[0].find_next_sibling()) and block.name == "div":
        intro = block.find("p")
        summary = clean_space(intro.get_text(" ")) if intro else ""
        if (70 <= len(summary) <= 650 and summary.endswith(".") and summary in page.text
                and not block.select_one("h1, h2, h3, form, nav")
                and not re.search(r"\b(?:deadline|fees?|registration|payment|apply)\b", summary, re.I)):
            result.update(summary=summary, topic_text=title + " " + summary)
    prices = set(re.findall(r"\bRegistration fee €\d+(?:[.,]\d{2})?\b(?![.,]\d)|"
                            r"\bFees: \d+ Swiss Francs(?: \(exclusive of VAT\))?\.(?: This includes [^.]+\.)?", text))
    if len(prices) > 1 or any(price not in page.text for price in prices):
        return {}
    if prices:
        cost = prices.pop()
        result.update(fee=cost.replace("Swiss Francs", "CHF"), fee_evidence=cost)
    grant = re.search(r"\bwe offer up to \w+ competitive travel grants for participants [^.]{3,250}\s*\.", text)
    if grant and grant[0] in page.text:
        result.update(funding_type=["travel grant"], funding_available=True,
                      funding_evidence=grant[0], funding_scope=grant[0])
    return result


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


def _school_with_conference(text: str, visible: str, headings: list[str]) -> dict:
    """A conference may extend a headline range without extending the course."""
    ranges = sorted(_date_ranges(text))
    if len(ranges) != 3:
        return {}
    (start, end, taught), (first, last, combined), (extra, finish, optional) = ranges
    if not (first == start and end + timedelta(days=1) == extra and last == finish
            and start.year == finish.year and any(combined in h for h in headings)):
        return {}
    schedule = re.search(
        rf"Dates: {re.escape(taught)} \(lectures (?:&|and) tutorials\), {re.escape(optional)} "
        r"\(optional participation in (?:the )?[^.()]{0,20}Conference [^.()]{2,95}\)\.", visible,
    )
    if (not schedule or text.count("Dates:") != 1 or schedule[0] not in text
            or not re.search(rf"{re.escape(taught)} [–—-] (?:PhD |Summer )?School:", visible)
            or not re.search(rf"{re.escape(optional)} [–—-] [^:]{{0,20}}Conference [^:]{{2,95}}:", visible)
            or re.search(r"\b(?:mandatory|compulsory|required) (?:conference|attendance|participation)|"
                         r"\b(?:must|have to|required to) attend\b|"
                         r"\b(?:conference|participation|attendance) is (?:mandatory|compulsory|required)\b", text, re.I)):
        return {}
    deadlines = _all_deadlines(text, start)
    if (len(deadlines) != 1 or deadlines[0][0] > start or deadlines[0][1] not in headings
            or not deadlines[0][1].startswith("Application deadline:")):
        return {}
    venue = re.search(r"\bVenue: (.{5,115}? Campus)\.", visible)
    description = re.search(r"\bProgramme Contents: (In-class lectures [^.]{30,450}\.)", visible)
    audience = re.search(r"\bEligibility (Candidates should: .{40,1000}?\.) Application process\b", visible)
    organizer = re.search(r"\bThe PhD School is organi[sz]ed by (?:the )?(.{10,325}?), and is .{0,30}sponsored by ", visible)
    price = re.search(r"\bThe registration fee for the ([^.!?]{2,95}PhD School [^.!?]{3,120}) is "
                      r"(€[1-9]\d{0,4} per participant) ?\.", visible)
    if not (venue and description and audience and organizer and price and price[1].endswith(str(start.year))
            and all(m[0] in text for m in (venue, description, audience, organizer, price))
            and any(h.endswith(price[1].partition("PhD School ")[2]) for h in headings)
            and len(re.findall(r"€|£|\$|\b(?:EUR|CHF|USD|GBP)\b", text)) == 1
            and "What the registration fee covers: Accommodation" in visible
            and "must be covered by the participants" in visible):
        return {}
    costs = re.search(r"What the registration fee covers: .{20,850}?must be covered by the participants[^.]*\.", visible)
    if not costs or f"{price[0]} {costs[0]}" not in text:
        return {}
    # Use one verbatim teaching passage. The organizer's department, site
    # navigation and optional conference can name unrelated disciplines.
    overview = re.search(r"\bThe PhD School (?:offers|covers|focuses on) [^.!?]{20,500}\.$",
                         visible[:organizer.start()].rstrip())
    topic_text = overview[0] if overview and overview[0] in text else description[1]
    # Included accommodation and free conference admission are purchased
    # benefits. Neither is a grant to attend the school.
    return dict(title=price[1], organizer=organizer[1], eligibility=audience[1],
                start_date=start, end_date=end, labelled_period=True, duration_evidence=schedule[0],
                location=venue[1], mode="in-person", mode_evidence=venue[0],
                summary=f"{description[1]} {schedule[0]}", topic_text=topic_text, fee=price[2],
                fee_evidence=f"{price[0]} {costs[0]}", funding_available=None, funding_type=[],
                funding_scope="", funding_evidence="")


def _field_sessions(text: str, visible: str, headings: list[str]) -> dict:
    """Capture consecutive, explicitly selectable weeks without borrowing an award deadline."""
    titles = [h for h in headings if re.fullmatch(r".{2,85}Summer 20\d\d [\w -]{0,40}Field School", h)]
    windows = list(re.finditer(r"\b(20\d\d) Field Season Dates: (.+?) Enrollment for the \1 field season\b", visible))
    if len(titles) != 1 or len(windows) != 1 or windows[0][0] not in text:
        return {}
    year, periods = windows[0].groups()
    ranges = sorted(_date_ranges(text))
    if (year not in titles[0] or len(ranges) < 3
            or not re.search(r"\btwo-week [\w -]{0,40}field school sessions\b", text, re.I)):
        return {}
    sessions = []
    for i, (start, end, span) in enumerate(ranges, 1):
        label = f"Session {i}: {_WEEKDAYS[start.weekday()].title()}, {span}"
        if (not periods.startswith(label) or f" to {_WEEKDAYS[end.weekday()].title()}, " not in span
                or start.year != end.year or str(start.year) != year
                or (end - start).days != 13 or (sessions and (start - sessions[-1].end_date).days != 1)):
            return {}
        periods = periods.removeprefix(label).strip()
        sessions.append(ProgrammeSession(f"Session {i}", start, end))
    if periods:
        return {}
    deadlines = _all_deadlines(text, ranges[0][0])
    if len(deadlines) != 1 or not re.match(r"deadline for scholarship applications\b", deadlines[0][1], re.I):
        return {}
    # The advertised per-session deposit is not the participation fee.
    prices = re.search(r"\bA special first-session rate of \$\d+ .{20,265}?The donation for a single "
                       r"two-week session for non-students is \$\d+ USD\.", visible)
    evidence = re.search(r"\bParticipants receive hands-on training in [^.]{10,260}\.", visible)
    if not prices or prices[0] not in text or not evidence or evidence[0] not in text:
        return {}
    return dict(title=titles[0], sessions=sessions, deadline=None, deadline_status="uncertain",
                fee=prices[0], fee_evidence=prices[0], mode_evidence=evidence[0],
                source_conflicts=["The scholarship deadline does not establish a general enrollment deadline."])


def resolved_schedule(page: Page) -> dict:
    """A registered school must prove its whole period independently of the weekly headings."""
    text = page.text
    if (not page.source.programme_key or page.source.layer == "discovery" or page.stale_if_error
            or page.source.url != page.url or not page.html
            or not any(key in text for key in ("Week 1", "optional participation in", "Field Season Dates:"))):
        return {}
    doc = BeautifulSoup(page.html, "html.parser")
    for node in doc.select("nav, aside, footer, script, style, [hidden], [aria-hidden=true]"):
        node.decompose()
    headings = [clean_space(node.get_text(" ")) for node in doc.select("h1,h2,h3,h4")]
    visible = clean_space(doc.get_text(" "))
    if "optional participation in" in text or "Field Season Dates:" in text:
        if re.search(r"\b(?:online|hybrid|virtual|closed|cancelled|canceled|postponed|sold out|tentative)\b", text, re.I):
            return {}
        if "Field Season Dates:" in text:
            return _field_sessions(text, visible, headings)
        return _school_with_conference(text, visible, headings)
    if "Week 1" not in text or _AMBIGUOUS.search(text):
        return {}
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
