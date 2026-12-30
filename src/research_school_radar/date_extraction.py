from __future__ import annotations

import json
import re
from datetime import date

from dateutil import parser as date_parser

from .models import ProgrammeSession
from .programme_scope import PROGRAMME_RE
from .utils import clean_space


def _safe_parse_date(value: str) -> date | None:
    value = value.strip()
    # ISO dates are year-first and must not be reinterpreted day-first
    # (dateutil with dayfirst=True turns 2026-03-08 into 3 August).
    iso = re.match(r"\d{4}-\d{2}-\d{2}", value)
    if iso:
        try:
            return date.fromisoformat(iso.group(0))
        except ValueError:
            return None
    # Strip ordinal suffixes so "1st March 2026" parses.
    cleaned = re.sub(r"(\d{1,2})\s?(?:st|nd|rd|th)\b", r"\1", value, flags=re.IGNORECASE)
    try:
        return date_parser.parse(cleaned, dayfirst=True).date()
    except (ValueError, OverflowError):
        return None


_SEP = r"(?:to|-|–|—|until|through)"
_RANGE_DAY = r"\d{1,2}(?:\s?(?:st|nd|rd|th)\b)?"
_WEEKDAY = r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)"
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_OPTIONAL_WEEKDAY = rf"(?:{_WEEKDAY}\s*,?\s*)?"
_MONTH_NAME = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?"

# Explicit heading syntax. Do not borrow a year from unrelated page text,
# a publication timestamp, or a previous application deadline.
_EDITION_SPAN = re.compile(
    rf"\b(?:(?i:(?:summer|winter|spring|autumn|training|doctoral) (?:school|institute|course))\s+"
    rf"(?P<year>20\d{{2}})(?: will (?:run|take place) from)?"
    rf"|[A-Z][A-Z0-9]{{1,11}}\s+(?P<acronym_year>20\d{{2}}) will (?:run|take place) from)"
    rf"\s+({_MONTH_NAME})\s+({_RANGE_DAY})\s*{_SEP}\s*(?:({_MONTH_NAME})\s+)?({_RANGE_DAY})\b"
    r"(?!,?\s*(?:20\d{2}\b|weeks?\b|months?\b|days?\b))"
)

# Ranges where both endpoints carry their own month and year.
_EXPLICIT_RANGE_PATTERNS = [
    rf"(?<!\d)({_RANGE_DAY}\s+{_MONTH_NAME},?\s+20\d{{2}})\s*{_SEP}\s*{_OPTIONAL_WEEKDAY}"
    rf"({_RANGE_DAY}\s+{_MONTH_NAME},?\s+20\d{{2}})\b",
    rf"\b({_MONTH_NAME}\s+{_RANGE_DAY}\s*,?\s+20\d{{2}}),?\s*{_SEP}\s*{_OPTIONAL_WEEKDAY}"
    rf"({_MONTH_NAME}\s+{_RANGE_DAY}\s*,?\s+20\d{{2}})\b",
    rf"(20\d{{2}}-\d{{2}}-\d{{2}})\s*{_SEP}\s*(20\d{{2}}-\d{{2}}-\d{{2}})",
]
_NUMERIC_SPAN = re.compile(
    rf"\b(\d{{1,2}})([./])(\d{{1,2}})\2(20\d{{2}})\s*{_SEP}\s*(\d{{1,2}})\2(\d{{1,2}})\2(20\d{{2}})\b"
)

# Compact ranges that share a month and/or year, e.g. "June 9-14, 2025",
# "9-14 June 2025", or "June 9 – June 14, 2025".
_COMPACT_RANGE_PATTERNS = [
    (
        rf"(?<![\d.])(\d{{1,2}})\.\s*{_SEP}\s*(\d{{1,2}})\.\s+({_MONTH_NAME})\s+(20\d{{2}})\b",
        lambda m: (f"{m[1]} {m[3]} {m[4]}", f"{m[2]} {m[3]} {m[4]}"),
    ),
    (
        rf"\bwill start on {_OPTIONAL_WEEKDAY}([A-Z][a-z]+\s+{_RANGE_DAY}) and will end on "
        rf"{_OPTIONAL_WEEKDAY}([A-Z][a-z]+\s+{_RANGE_DAY}),?\s+(20\d{{2}})",
        lambda m: (f"{m.group(1)} {m.group(3)}", f"{m.group(2)} {m.group(3)}"),
    ),
    (
        rf"\b({_MONTH_NAME}\s+{_RANGE_DAY}|{_RANGE_DAY}\s+{_MONTH_NAME})\s*{_SEP}\s*{_OPTIONAL_WEEKDAY}"
        rf"({_MONTH_NAME}\s+{_RANGE_DAY}|{_RANGE_DAY}\s+{_MONTH_NAME})\s*,?\s+(20\d{{2}})\b",
        lambda m: (f"{m.group(1)} {m.group(3)}", f"{m.group(2)} {m.group(3)}"),
    ),
    (
        rf"\b({_MONTH_NAME})\s+({_RANGE_DAY})\s*{_SEP}\s*{_OPTIONAL_WEEKDAY}({_RANGE_DAY})\s*,?\s+(20\d{{2}})\b",
        lambda m: (f"{m.group(2)} {m.group(1)} {m.group(4)}", f"{m.group(3)} {m.group(1)} {m.group(4)}"),
    ),
    (
        # Never read the final two digits of a four-digit year as a second start day.
        rf"(?<!\d)({_RANGE_DAY})\s*{_SEP}\s*{_OPTIONAL_WEEKDAY}({_RANGE_DAY})\s+({_MONTH_NAME})\s*,?\s+(20\d{{2}})\b",
        lambda m: (f"{m.group(1)} {m.group(3)} {m.group(4)}", f"{m.group(2)} {m.group(3)} {m.group(4)}"),
    ),
]


# A date range introduced by these words is a logistics window (hotel booking,
# payment, reservation), not the event itself — so it must not be taken as the
# school's duration.
_NON_EVENT_RANGE_CONTEXT = re.compile(
    r"accommodation|hotel|lodging|reservation|booking|payment", re.I
)
_APPLICATION_RANGE_CONTEXT = re.compile(
    r"(?<!call for )\b(?:applications?|registration|submissions?)"
    r"(?: for (?:summer|winter|spring|autumn) 20\d{2})?"
    r"(?:\s+(?:period|window|dates?|(?:(?:are|is) )?open|(?:are|will be) accepted|from|runs?)){0,3}\s*:?\s*$", re.IGNORECASE
)
_NAMED_DATE = rf"(?:{_RANGE_DAY}\s+{_MONTH_NAME}\s+20\d{{2}}|{_MONTH_NAME}\s+{_RANGE_DAY},?\s+20\d{{2}})"
_SEASON = r"(?:summer|winter|spring|autumn|fall)"
_SCHOOL_WINDOW = re.compile(
    rf"\bapplications for (?:the )?(?:(?:(20\d{{2}}) )?{_SEASON} school (?:are|will be) accepted"
    rf"|{_SEASON} (20\d{{2}}) (?:are|will be) open"
    rf"|{_SEASON} school (20\d{{2}}) can be submitted) "
    rf"(?:from )?{_OPTIONAL_WEEKDAY}({_NAMED_DATE}|{_MONTH_NAME}\s+{_RANGE_DAY}),?\s*{_SEP}\s*"
    rf"{_OPTIONAL_WEEKDAY}({_NAMED_DATE})\b", re.I,
)
_ACCEPTED_REGISTRATION = re.compile(
    rf"\bregistration for accepted (?:applicants|students|participants) (?:will be|is) open from "
    rf"{_OPTIONAL_WEEKDAY}{_NAMED_DATE},?\s*{_SEP}\s*{_OPTIONAL_WEEKDAY}{_NAMED_DATE}\b", re.I,
)
_TIMED_DATE = rf"({_NAMED_DATE}|{_RANGE_DAY}\s+{_MONTH_NAME},\s+20\d{{2}}),?\s+(?:[01]?\d|2[0-3]):[0-5]\d\b"
_LABELLED_TIMES = re.compile(
    rf"\bstart date and time\s*:\s*{_TIMED_DATE}\s+end(?: date and time)?\s*:\s*{_TIMED_DATE}", re.I,
)
_EVENT_TIMES = re.compile(
    rf"\bevent start date(?:\s*:)?\s+{_TIMED_DATE}\s+(?P<zone>UTC|GMT|CET|CEST)\s+"
    rf"event end date(?:\s*:)?\s+{_TIMED_DATE}\s+(?P=zone)\b", re.I,
)
_PROGRAMME_LABEL = r"(20\d{2})\s+program(?:me)?\s+(?:information|details)\s+dates"
_SCHEDULE_LABEL = re.compile(rf"\b(?:event start date\b|(?:start date and time|{_PROGRAMME_LABEL})\s*:)", re.I)
_PROGRAMME_DATES = re.compile(
    rf"{_PROGRAMME_LABEL}\s*:\s*({_MONTH_NAME}\s+{_RANGE_DAY})\s*{_SEP}\s*({_MONTH_NAME}\s+{_RANGE_DAY})\b"
    rf"(?!\s*[,;]?\s*(?:\d|/|{_MONTH_NAME}\b|weeks?\b|days?\b|months?\b|or\b|and\b))", re.I,
)
_OTHER_WINDOW = re.compile(
    r"\b(?:applications?|submission|registration|deadlines?|arrival|departure|housing|session|track|webinar)\b", re.I,
)
_PAIRED_DATES = re.compile(
    rf"\b(?P<prefix>program(?:me)? )?start date:\s*(?:(?P<begin>{_WEEKDAY}),? )?({_NAMED_DATE})"
    rf"\s+(?(prefix)(?P=prefix))end date:\s*(?:(?P<finish>{_WEEKDAY}),? )?({_NAMED_DATE})\b", re.I,
)
_COHORT_DATES = re.compile(
    rf"\b(?=Summer 20\d{{2}} dates:|20\d{{2}} program(?:me)? dates:)"
    rf"(?:Summer )?(20\d{{2}}) (?:program(?:me)? )?dates:\s*{_OPTIONAL_WEEKDAY}({_MONTH_NAME}\s+{_RANGE_DAY})"
    rf"(?: \(Orientation\))?\s*{_SEP}\s*{_OPTIONAL_WEEKDAY}({_MONTH_NAME}\s+{_RANGE_DAY})"
    r"\b(?!,?\s*(?:\d|weeks?|months?|days?|or|and)\b|,?\s*20\d{2})", re.I,
)
_COHORT_NARRATIVE = re.compile(
    rf"\bprogram(?:me)? (?:starting|begins? on) ({_MONTH_NAME}\s+{_RANGE_DAY}) "
    rf"and (?:ending|ends? on) ({_MONTH_NAME}\s+{_RANGE_DAY}),?\s+(20\d{{2}})\b", re.I,
)
_FIXED_PROGRAM = re.compile(
    rf"\bprogram(?:me)? (?:begins?|starts?) (?:on )?({_NAMED_DATE}) and ends? (?:on )?({_NAMED_DATE})\b", re.I,
)
_SEASON_PROGRAM = re.compile(
    rf"\b(?:for {_SEASON} (?P<year>20\d{{2}}), the program(?:me)? will begin on |"
    r"program(?:me)? in (?P<edition>20\d{2}), from )"
    rf"(?:(?P<dow1>{_WEEKDAY}),? )?(?P<first>{_MONTH_NAME} {_RANGE_DAY}) "
    rf"(?:and run through|through|to) (?:(?P<dow2>{_WEEKDAY}),? )?(?P<last>{_MONTH_NAME} {_RANGE_DAY})"
    r"(?=[.!?](?:\s|$)|$)", re.I,
)
_SCHOOL_NARRATIVE = re.compile(
    rf"\b(?P<year>20\d{{2}}) (?P<school>{_SEASON} school) on [^.!?;\d]{{3,120}}\. The (?P=school) "
    rf"(?:is to|will) take place from the (?P<first>{_RANGE_DAY} of {_MONTH_NAME}) to the "
    rf"(?P<last>{_RANGE_DAY} of {_MONTH_NAME})(?=[.!?](?:\s|$)|$)", re.I,
)
_TIMED_SPAN = re.compile(rf"\b{_TIMED_DATE}\s*{_SEP}\s*{_TIMED_DATE}", re.I)


def _season_endpoints(match: re.Match) -> tuple[date | None, date | None]:
    """Keep the year within the same programme statement and verify any weekdays."""
    fields = match.groupdict()
    year = fields["year"] or fields["edition"]
    first, last = (_safe_parse_date(f"{match[key].replace(' of ', ' ')} {year}") for key in ("first", "last"))
    for day, key in ((first, "dow1"), (last, "dow2")):
        if day and fields.get(key) and fields[key].casefold() != _WEEKDAYS[day.weekday()]:
            return None, None
    return first, last


def _date_ranges(text: str, *, application_window: bool = False) -> list[tuple[date, date, str]]:
    """Distinct (start, end, evidence) ranges, in pattern-priority order.

    Separate teaching from explicitly labelled application periods. Neither
    should include accommodation, payment or reservation dates."""
    ranges: list[tuple[date, date, str]] = []
    seen: set[tuple[date, date]] = set()
    admissions = [*_SCHOOL_WINDOW.finditer(text), *_ACCEPTED_REGISTRATION.finditer(text)]

    def add(match: re.Match, start: date | None, end: date | None) -> None:
        if not (start and end) or not (0 <= (end - start).days <= 120):
            return
        if (start, end) in seen:
            return
        context = text[max(0, match.start() - 60):match.start()]
        # A flattened next heading can look like a trailing year, including
        # after an abbreviated month. Never resolve a conflicting edition.
        heading = re.search(rf"\b{_PROGRAMME_LABEL}\s*:\s*$", context, re.I)
        if not heading:
            heading = re.search(r"\bprogram(?:me)? in (20\d{2}), from\s*$", context, re.I)
        if heading and (start.year != int(heading[1]) or end.year != start.year):
            return
        window = any(m.start() < match.start() and match.end() <= m.end() for m in admissions)
        if (_NON_EVENT_RANGE_CONTEXT.search(context)
                or (window or bool(_APPLICATION_RANGE_CONTEXT.search(context))) != application_window):
            return
        seen.add((start, end))
        ranges.append((start, end, clean_space(match.group(0))))

    for pattern in _EXPLICIT_RANGE_PATTERNS:
        for match in re.finditer(pattern, text):
            add(match, _safe_parse_date(match.group(1)), _safe_parse_date(match.group(2)))
    for pattern, build in _COMPACT_RANGE_PATTERNS:
        for match in re.finditer(pattern, text):
            start_str, end_str = build(match)
            add(match, _safe_parse_date(start_str), _safe_parse_date(end_str))
    for match in _EDITION_SPAN.finditer(text):
        prior = text[max(0, match.start() - 40):match.start()]
        if re.search(r"\b(?:applications?|registration|deadline|submission)\s+(?:for\s+)?$", prior, re.I):
            continue
        school_year, acronym_year, month, first, end_month, last = match.groups()
        year = school_year or acronym_year
        add(match, _safe_parse_date(f"{first} {month} {year}"),
            _safe_parse_date(f"{last} {end_month or month} {year}"))
    for match in _NUMERIC_SPAN.finditer(text):
        # Only a day above 12 disambiguates the order for the whole pair.
        d1, m1, y1, d2, m2, y2 = map(int, match.group(1, 3, 4, 5, 6, 7))
        if max(d1, d2) > 12:
            try:
                add(match, date(y1, m1, d1), date(y2, m2, d2))
            except ValueError:
                continue
    if not ranges and not application_window and PROGRAMME_RE.search(text):
        # Only adjacent labelled endpoints. A payroll date, residency window
        # or reference deadline elsewhere on the page cannot supply the year.
        labelled = [match for pattern in (_PAIRED_DATES, _COHORT_DATES, _COHORT_NARRATIVE, _FIXED_PROGRAM,
                                          _SEASON_PROGRAM, _SCHOOL_NARRATIVE, _TIMED_SPAN)
                    for match in pattern.finditer(text)]
        if len(labelled) == 1:
            match = labelled[0]
            context = text[max(0, match.start() - 42):match.start()].rstrip()
            if match.re is _COHORT_DATES:
                context = re.sub(r"\bDates and Deadlines$", "", context, flags=re.I)
            if match.re is _PAIRED_DATES and re.match(r"\s+course period:", text[match.end():], re.I):
                # A course factsheet can place its complete cutoff immediately
                # before both teaching labels. A bare application label still blocks.
                context = re.sub(rf"\bapplication deadline:\s*{_NAMED_DATE}$", "", context, flags=re.I)
            if match.re is _TIMED_SPAN:
                heading = text[max(0, match.start() - 280):match.start()]
                if (not PROGRAMME_RE.search(heading)
                        or not re.search(r"\blocation:\s*[^.:;!?]{2,70}$", heading, re.I)
                        or _OTHER_WINDOW.search(heading)):
                    return ranges
            if not (_OTHER_WINDOW.search(context) or _APPLICATION_RANGE_CONTEXT.search(context)):
                if match.re is _PAIRED_DATES:
                    start, end = _safe_parse_date(match[3]), _safe_parse_date(match[5])
                    if (start and end and (not match["begin"] or match["begin"].lower() == _WEEKDAYS[start.weekday()])
                            and (not match["finish"] or match["finish"].lower() == _WEEKDAYS[end.weekday()])):
                        add(match, start, end)
                    return ranges
                if match.re in (_SEASON_PROGRAM, _SCHOOL_NARRATIVE):
                    add(match, *_season_endpoints(match))
                    return ranges
                first, last = match.groups()[-2:]
                if match.re is _COHORT_DATES:
                    first, last = f"{first} {match[1]}", f"{last} {match[1]}"
                elif match.re is _COHORT_NARRATIVE:
                    first, last = f"{match[1]} {match[3]}", f"{match[2]} {match[3]}"
                add(match, _safe_parse_date(first), _safe_parse_date(last))
    if not application_window and not ranges and ":" in text:
        # Only adjacent time labels under a single matching programme heading.
        # Do not pair a start in one card with an end farther down the page.
        labels = list(_SCHEDULE_LABEL.finditer(text))
        if len(labels) != 1:
            return ranges
        pos = labels[0].start()
        event = _EVENT_TIMES.match(text, pos)
        heading = text[max(0, pos - (220 if event else 120)):pos]
        years = re.findall(r"\b20\d{2}\b", heading)
        if _OTHER_WINDOW.search(heading) or _NON_EVENT_RANGE_CONTEXT.search(heading):
            return ranges
        if event:
            # A post timestamp can be in the previous year. Bind the year to
            # the school name, never to a date on the news byline.
            names = list(PROGRAMME_RE.finditer(heading))
            if len(names) != 1 or len(re.findall(r"\bevent end date\b", text, re.I)) != 1:
                return ranges
            edition = re.match(r"\s+(20\d{2})\b", heading[names[0].end():])
            start, end = _safe_parse_date(event[1]), _safe_parse_date(event[3])
            if edition and start and end and start < end and start.year == end.year == int(edition[1]):
                add(event, start, end)
        elif match := _LABELLED_TIMES.match(text, pos):
            start, end = map(_safe_parse_date, match.groups())
            if (start and end and start.year == end.year and years == [str(start.year)]
                    and PROGRAMME_RE.search(heading)):
                add(match, start, end)
        elif match := _PROGRAMME_DATES.match(text, pos):
            year, first, last = match.groups()
            if not years or years == [year]:
                add(match, _safe_parse_date(f"{first} {year}"), _safe_parse_date(f"{last} {year}"))
    return ranges


def strip_edition_dates(heading: str) -> str:
    """Keep an explicit school heading and its year, ahead of the date/location."""
    span = _EDITION_SPAN.search(heading)
    if span and span["year"]:
        return heading[:span.end("year")]
    return heading


def _extract_dates(text: str) -> tuple[date | None, date | None]:
    ranges = _date_ranges(text)
    return (ranges[0][0], ranges[0][1]) if ranges else (None, None)


_JSONLD_EVENT_TYPES = {
    "event",
    "educationevent",
    "businessevent",
    "socialevent",
    "festival",
    "course",
    "courseinstance",
}


def _iter_jsonld_nodes(data: object):
    if isinstance(data, list):
        for item in data:
            yield from _iter_jsonld_nodes(item)
    elif isinstance(data, dict):
        graph = data.get("@graph")
        if isinstance(graph, list):
            for item in graph:
                yield from _iter_jsonld_nodes(item)
        else:
            yield data


def _jsonld_date(value: object) -> date | None:
    # JSON-LD dates are ISO 8601 (year first), so they must not be parsed with
    # the day-first assumption used for free-text European dates.
    if isinstance(value, list):
        value = value[0] if value else None
    if not isinstance(value, str):
        return None
    match = re.match(r"(\d{4}-\d{2}-\d{2})", value)
    if match:
        try:
            return date.fromisoformat(match.group(1))
        except ValueError:
            return None
    try:
        return date_parser.parse(value).date()
    except (ValueError, OverflowError):
        return None


def _jsonld_location(value: object) -> str:
    if isinstance(value, list):
        value = value[0] if value else None
    if isinstance(value, str):
        return clean_space(value)
    if isinstance(value, dict):
        name = clean_space(str(value.get("name", "")))
        address = value.get("address", "")
        if isinstance(address, dict):
            parts = [
                str(address.get("addressLocality", "")),
                str(address.get("addressRegion", "")),
                str(address.get("addressCountry", "")),
            ]
            address = ", ".join(clean_space(part) for part in parts if clean_space(part))
        else:
            address = clean_space(str(address))
        return ", ".join(part for part in [name, address] if part)
    return ""


def _jsonld_event_nodes(html: str):
    """Keep the original event identity available for same-page checks."""
    if not html:
        return
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all("script", attrs={"type": re.compile("ld\\+json", re.IGNORECASE)}):
        raw = tag.string or tag.get_text() or ""
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            continue
        for node in _iter_jsonld_nodes(data):
            if not isinstance(node, dict):
                continue
            node_type = node.get("@type", "")
            types = node_type if isinstance(node_type, list) else [node_type]
            if any(str(value).lower() in _JSONLD_EVENT_TYPES for value in types):
                yield node


def _jsonld_events(html: str) -> list[dict]:
    """Dated schema.org Event/Course records embedded in the page source."""
    events = []
    for node in _jsonld_event_nodes(html):
        start = _jsonld_date(node.get("startDate"))
        if start is not None:
            events.append({
                "start_date": start,
                "end_date": _jsonld_date(node.get("endDate")) or start,
                "location": _jsonld_location(node.get("location")),
                "name": clean_space(str(node.get("name", ""))),
                "sessions": _jsonld_sessions(node),
            })
    return events


def _jsonld_sessions(node: dict) -> list[ProgrammeSession]:
    raw = node.get("subEvent", node.get("subEvents", []))
    values = raw if isinstance(raw, list) else [raw]
    sessions: list[ProgrammeSession] = []
    for index, item in enumerate(values, start=1):
        if not isinstance(item, dict):
            continue
        start = _jsonld_date(item.get("startDate"))
        end = _jsonld_date(item.get("endDate")) or start
        if start is None or end is None or not 0 <= (end - start).days <= 60:
            continue
        name = clean_space(str(item.get("name", ""))) or f"Session {index}"
        sessions.append(ProgrammeSession(name=name, start_date=start, end_date=end))
    return sessions if len(sessions) >= 2 else []


# A single date in any common form: "8 March 2026", "1st March 2026",
# "March 8, 2026", "15 Jan 2026", "2026-03-08", "8/3/2026", "08.03.2026", "11-05-2026".
_DAY_NUM = r"\d{1,2}(?:\s?(?:st|nd|rd|th)\b)?"
_SINGLE_DATE = (
    rf"(?:{_DAY_NUM}\s+{_MONTH_NAME},?\s+20\d{{2}}"
    rf"|{_MONTH_NAME}\s+{_DAY_NUM},?\s+20\d{{2}}"
    rf"|20\d{{2}}-\d{{2}}-\d{{2}}"
    rf"|\d{{1,2}}[./-]\d{{1,2}}[./-]20\d{{2}})"
)
_NO_YEAR_DATE = rf"\b(?:{_MONTH_NAME}\s+{_DAY_NUM}|{_DAY_NUM}\s+{_MONTH_NAME})\b"

_DATED_OPENING = re.compile(
    rf"\b(?:applications?|registration)\s+(?:will open|open(?:s)?|can be made beginning)(?:\s*:)?\s+(?:on\s+)?{_OPTIONAL_WEEKDAY}"
    rf"({_MONTH_NAME}\s+{_DAY_NUM},?\s+20\d{{2}}|{_DAY_NUM}\s+{_MONTH_NAME}\s+20\d{{2}}|20\d{{2}}-\d{{2}}-\d{{2}})\b",
    re.I,
)


def school_application_period(text: str, event_start: date | None = None) -> tuple[date, date, str] | None:
    """Only a single named school application window can supply both endpoints."""
    periods = list(_SCHOOL_WINDOW.finditer(text))
    if len(periods) != 1:
        return None
    match = periods[0]
    if re.search(r"\b(?:grants?|financial aid|fee waivers?|scholarships?|visas?|housing|accommodation|early[- ]bird|priority|support|"
                 r"travel|funding|abstract|proposal|poster|faculty|teaching|late)\s+$",
                 text[max(0, match.start() - 40):match.start()], re.I):
        return None
    named_year, season_year, school_year, first, last = match.groups()
    edition = named_year or season_year or school_year
    closes = _safe_parse_date(last)
    if not closes or (event_start and closes > event_start):
        return None
    if edition and event_start and int(edition) != event_start.year:
        return None
    if not re.search(r"20\d{2}$", first):
        first += f" {closes.year}"
    opens = _safe_parse_date(first)
    if opens and 0 < (closes - opens).days <= 365:
        return opens, closes, match[0]
    return None


def labelled_application_opening(text: str) -> bool:
    """A full, labelled application date. Exclude other award and registration rounds."""
    for match in _DATED_OPENING.finditer(text):
        if not re.match(r"applications? opens?\s*:", match[0], re.I):
            continue
        if not re.search(r"\b(?:grant|scholarship|bursary|award|waiver|aid|visa|housing|funding|"
                         r"support|travel|poster|abstract|early[- ]bird|late|priority|staff|faculty)s?\s+$",
                         text[max(0, match.start()-48):match.start()], re.I):
            return True
    return False


def application_opening(text: str, deadline: date | None) -> tuple[date, str] | None:
    """A dated future-tense notice can outlive its opening day on a call page."""
    if not deadline:
        return None
    matches = list(_DATED_OPENING.finditer(text))
    if (period := school_application_period(text)) and deadline == period[1]:
        # Registration is a separate step for students who have been accepted.
        for m in matches:
            if m[0].lower().startswith("registration") or _safe_parse_date(m[1]) == period[0]:
                continue
            # In date-first timelines both labels follow their own dates.
            preceding = re.search(rf"({_NAMED_DATE})\s*$", text[max(0, m.start() - 32):m.start()], re.I)
            if not (preceding and _safe_parse_date(preceding[1]) == period[0]
                    and _safe_parse_date(m[1]) == period[1]
                    and re.match(r"\s+applications? closes?\b", text[m.end():], re.I)):
                return None
        return period[0], period[2]
    if not matches:
        return None
    # A headline and a timeline can repeat the same opening. They must
    # describe the same process, and every explicit date must agree.
    if len({m[0].lower().startswith("registration") for m in matches}) > 1:
        return None
    dates = {_safe_parse_date(m[1]) for m in matches}
    if len(dates) != 1:
        return None
    opening = dates.pop()
    if opening and 0 <= (deadline - opening).days <= 365:
        return opening, matches[0][0]
    return None


_DEADLINE_PATTERN = (
    r"(?:deadlines?\s+student application\b|(?:application|registration|submission|abstract) deadline\b"
    r"|deadline\b|apply by|apply before|applications?\s+(?:close[sd]?|are due|due)"
    r"|registration\s+period\s+until|(?:registration|applications?)\s+(?:(?:is|are)\s+)?(?:(?:now\s+)?open\s+)?until"
    r"|closing date|last date|\bregister\b(?:\s+\w+){0,5}\s+(?:latest|no later than)\s+on)"
    rf"[^.\n]{{0,40}}?({_SINGLE_DATE})"
)
_DEADLINE_NO_YEAR_PATTERN = (
    r"(?:application deadline|registration deadline|submission deadline|abstract deadline"
    r"|deadline for applications?|applications?\s+deadline\b|deadline\b|apply by|apply before"
    r"|applications?\s+(?:close[sd]?|are due|due)|closing date|last date"
    r"|registration\s+period\s+until|(?:registration|applications?)\s+(?:(?:is|are)\s+)?(?:open\s+)?until"
    r"|\bregister\b(?:\s+\w+){0,5}\s+(?:latest|no later than)\s+on)"
    rf"[^.\n]{{0,40}}?({_NO_YEAR_DATE})(?!\s*,?\s*20\d{{2}})"
)
_DATE_BEFORE_APPLICATION_DEADLINE_NO_YEAR = re.compile(
    rf"({_NO_YEAR_DATE})(?!\s*,?\s*20\d{{2}})"
    rf"(?:(?!{_NO_YEAR_DATE})[^.\n]){{0,90}}?"
    r"(?:application\s+deadline|deadline\s+for\s+applications?|applications?\s+deadline)\b",
    flags=re.IGNORECASE,
)
_REGISTRATION_OPEN_RANGE_NO_YEAR = re.compile(
    rf"({_NO_YEAR_DATE})\s*(?:-|–|—|to|until|through)\s*({_NO_YEAR_DATE})\s*:\s*(?:registration|applications?)\s+open",
    flags=re.IGNORECASE,
)
_REGISTRATION_OPEN_UNTIL_NO_YEAR = re.compile(
    rf"(?:registration|applications?)\s+(?:opens?\s+)?until\s+({_NO_YEAR_DATE})\b(?!\s*,?\s*20\d{{2}})",
    flags=re.IGNORECASE,
)
_PAYMENT_MILESTONE = re.compile(
    r"\b(?:payment deadline|deadline (?:for|of|to) (?:the )?(?:(?:course|registration|tuition) )?"
    r"(?:fees? )?(?:payment|paying|pay)|payment (?:is |are )?due|must be paid)\b"
    rf"(?:\s+(?:is|set|for|on|before|by|until|the|fees?|extended)){{0,5}}\s*[:–—-]?\s*"
    rf"{_OPTIONAL_WEEKDAY}(?:{_SINGLE_DATE}|{_NO_YEAR_DATE})\b", re.I,
)
_DECISION_MILESTONE = re.compile(
    r"\b(?:(?:selection|decision|notification) deadline|deadline for (?:selection|decisions?|notification))\b"
    rf"\s*(?:is\s+)?[:–—-]?\s*{_OPTIONAL_WEEKDAY}(?:{_SINGLE_DATE}|{_NO_YEAR_DATE})\b", re.I,
)
_ORDINAL_APPLICATION = re.compile(
    rf"\bapplication deadline\s*:\s*(\d{{1,2}})\s?(?:st|nd|rd|th) of ({_MONTH_NAME})\b"
    r"(?![,\s]+(?:\d|to\b|until\b)|\s*[-–—/])", re.I,
)
_TEACHING_PROPOSAL = re.compile(r"\b(?:course|tutorial|workshop|lecture) proposals?\b", re.I)
_TWO_STEP_START = re.compile(r"\b(?:you )?apply(?: (?:to|for) [^.!?:;]{1,100})? in two steps\s*:", re.I)
_TWO_STEP_END = re.compile(rf"\bboth steps must be completed by\s+({_NAMED_DATE})(?=\s*(?:[.!?]|$))", re.I)
_SEPARATE_PROCESS = re.compile(
    r"\b(?:scholarships?|funding|grants?|bursar(?:y|ies)|travel|visas?|housing|fees?|registration|"
    r"abstracts?|posters?|proposals?|tracks?|sessions?|early[- ]bird|deadlines?)\b", re.I,
)
_ACCEPTED_WINDOW = re.compile(
    rf"\bapplications (?:are|will be) accepted from\s+({_NAMED_DATE})\s*{_SEP}\s*({_NAMED_DATE})\b", re.I,
)


def _two_step_deadline(text: str, event_start: date | None) -> tuple[date, str] | None:
    """Only a joint cutoff for the form and a reference on a single call."""
    starts = list(_TWO_STEP_START.finditer(text))
    ends = list(_TWO_STEP_END.finditer(text))
    if len(starts) != 1 or len(ends) != 1:
        return None
    intro, cutoff = starts[0], ends[0]
    if not 0 < cutoff.start() - intro.end() <= 450 or not PROGRAMME_RE.search(text):
        return None
    instructions = text[intro.end():cutoff.start()]
    context = text[max(0, intro.start() - 60):cutoff.start()]
    if (_SEPARATE_PROCESS.search(context) or _NON_EVENT_RANGE_CONTEXT.search(context)
            or not re.search(r"\bapplication form\b", instructions, re.I)
            or not re.search(r"\b(?:recommendation|reference) letter\b", instructions, re.I)):
        return None
    ranges = _date_ranges(text)
    deadline = _safe_parse_date(cutoff[1])
    if (len(ranges) == 1 and deadline and deadline <= ranges[0][0]
            and all(int(year) == ranges[0][0].year for year in re.findall(r"\b20\d{2}\b", intro[0]))
            and (event_start is None or event_start == ranges[0][0])):
        return deadline, clean_space(text[intro.start():cutoff.end()])
    return None


def _all_deadlines(text: str, event_start: date | None = None) -> list[tuple[date, str]]:
    """All (date, evidence) deadlines on the page, earliest first. A page can
    list an early-bird and a regular deadline; the regular one is the latest."""
    found: list[tuple[date, str]] = []
    seen: set[date] = set()
    # Date-first milestone lists: do not attach "Application Deadline" to
    # the following acceptance-announcement date after HTML whitespace folding.
    date_first = list(re.finditer(
        rf"({_SINGLE_DATE})\s*[:–—-]\s*(?:application|registration)\s+deadline\b",
        text, flags=re.IGNORECASE,
    ))
    for match in date_first:
        parsed = _safe_parse_date(match.group(1))
        if parsed and parsed not in seen:
            seen.add(parsed)
            found.append((parsed, clean_space(match.group(0))))
    # A deadline heading can introduce an entire application window. Keep
    # the closing endpoint and never read its opening as another deadline.
    windows = list(_ACCEPTED_WINDOW.finditer(text))
    for window in windows:
        if re.search(r"\b(?:funding|scholarship|grant|waiver|visa|housing|financial aid)\s+$",
                     text[max(0, window.start() - 30):window.start()], re.I):
            continue
        opens, closes = map(_safe_parse_date, window.groups())
        if opens and closes and opens < closes and closes not in seen:
            seen.add(closes)
            found.append((closes, clean_space(window[0])))
    windows.extend(_SCHOOL_WINDOW.finditer(text))
    period = school_application_period(text, event_start)
    if period and period[1] not in seen:
        seen.add(period[1])
        found.append((period[1], period[2]))
    # Once a place has been offered, a later payment date cannot extend the
    # application window. Mask it for both forward and date-first matches,
    # including yearless dates in flattened milestone lists.
    text = _PAYMENT_MILESTONE.sub(lambda match: "." * len(match[0]), text)
    text = _DECISION_MILESTONE.sub(lambda match: "." * len(match[0]), text)
    for match in re.finditer(
        rf"\b(?:applications for summer (20\d{{2}}) are due|applications? will close on|application materials due:|"
        rf"applications must be submitted (?:before|no later than))\s+{_OPTIONAL_WEEKDAY}({_NAMED_DATE})\b",
        text, re.I,
    ):
        if re.search(r"\b(?:funding|scholarship|grant|waiver|visa|housing|financial aid|support|"
                     r"accommodation|early[- ]bird|priority|poster|abstract|proposal|travel|late)\s+$",
                     text[max(0, match.start() - 30):match.start()], re.I):
            continue
        if match[1] and event_start and int(match[1]) != event_start.year:
            continue
        parsed = _safe_parse_date(match[2])
        if parsed and parsed not in seen:
            seen.add(parsed)
            found.append((parsed, clean_space(match[0])))
    # Keep "all" and require the date immediately after the submission cue.
    # A scholarship, reference or application for a fee waiver has its own cutoff.
    for match in re.finditer(
        rf"(?:\ball applications must be submitted by|(?:^|(?<=[.!?:] )|(?<=20\d\d ))"
        rf"applications (?:will be|are) accepted through)\s+{_OPTIONAL_WEEKDAY}({_SINGLE_DATE})\b", text, re.I,
    ):
        parsed = _safe_parse_date(match[1])
        if parsed and parsed not in seen:
            seen.add(parsed)
            found.append((parsed, clean_space(match[0])))
    for match in re.finditer(_DEADLINE_PATTERN, text, flags=re.IGNORECASE):
        if _ORDINAL_APPLICATION.match(text, match.start()):
            # An intervening yearless day cannot label a later full date.
            continue
        if (period and re.match(r"applications?\s+closes?\b", match[0], re.I)
                and re.search(rf"\b{_NAMED_DATE}\s*$", text[max(0, match.start()-32):match.start()], re.I)
                and re.match(r"\s+applicants are notified\b", text[match.end():], re.I)):
            # A flattened date-first timeline puts the decision date after
            # "application closes". The explicit window already supplies it.
            continue
        if any(item.start() <= match.start(1) < item.end() for item in windows):
            continue
        if _TEACHING_PROPOSAL.search(match[0]):
            continue
        if any(item.start() <= match.start() < item.end() for item in date_first):
            continue
        parsed = _safe_parse_date(match.group(1))
        if parsed and parsed not in seen:
            seen.add(parsed)
            found.append((parsed, clean_space(match.group(0))))
    if event_start is not None:
        # A day written as "15th of March" needs a single dated edition.
        # Don't map priority rounds, other cohorts or a conflicting year.
        if (ordinal := _ORDINAL_APPLICATION.search(text)) and not re.search(
            r"\b(?:priority|grant|funding|scholarship|early|visa|housing|travel|support)\s+$",
            text[max(0, ordinal.start() - 28):ordinal.start()], re.I,
        ):
            ranges = _date_ranges(text)
            if (len(ranges) == 1 and ranges[0][0] == event_start
                    and not _ORDINAL_APPLICATION.search(text, ordinal.end())):
                parsed = _infer_no_year_date(f"{ordinal[1]} {ordinal[2]}", event_start)
                if parsed and parsed not in seen and 0 < (event_start - parsed).days <= 180:
                    seen.add(parsed)
                    found.append((parsed, clean_space(ordinal[0])))
        for parsed, evidence in _no_year_deadlines(text, event_start):
            if parsed and parsed not in seen:
                seen.add(parsed)
                found.append((parsed, evidence))
    if not found and "both steps" in text.lower() and (joint := _two_step_deadline(text, event_start)):
        found.append(joint)
    found.sort(key=lambda item: item[0])
    return found


def _no_year_deadlines(text: str, event_start: date) -> list[tuple[date, str]]:
    # Never reinterpret any part of a complete date as a yearless date.
    # In particular, "15 Nov 2026" must not also match "Nov 20".
    # Mask with a sentence boundary. Spaces let the remaining start of a
    # programme range bind to the next label across an erased explicit date.
    text = re.sub(_SINGLE_DATE, lambda match: "." * len(match.group()), text, flags=re.IGNORECASE)
    found: list[tuple[date, str]] = []
    date_first_matches = list(_DATE_BEFORE_APPLICATION_DEADLINE_NO_YEAR.finditer(text))
    for match in date_first_matches:
        parsed = _infer_no_year_date(match.group(1), event_start)
        if parsed:
            found.append((parsed, clean_space(match.group(0))))
    for match in re.finditer(_DEADLINE_NO_YEAR_PATTERN, text, flags=re.IGNORECASE):
        if _ORDINAL_APPLICATION.match(text, match.start()):
            continue
        if _TEACHING_PROPOSAL.search(match[0]):
            continue
        # If the deadline phrase belongs to a date immediately before it, do
        # not let the forward pattern attach that phrase to the next milestone
        # (for example, an invitation-notification date).
        if any(item.start() <= match.start() <= item.end() for item in date_first_matches):
            continue
        parsed = _infer_no_year_date(match.group(1), event_start)
        if parsed:
            found.append((parsed, clean_space(match.group(0))))
    for pattern in (_REGISTRATION_OPEN_RANGE_NO_YEAR, _REGISTRATION_OPEN_UNTIL_NO_YEAR):
        for match in pattern.finditer(text):
            parsed = _infer_no_year_date(match.group(match.lastindex or 1), event_start)
            if parsed:
                found.append((parsed, clean_space(match.group(0))))
    return found


def _infer_no_year_date(value: str, event_start: date) -> date | None:
    try:
        parsed = date_parser.parse(f"{value} {event_start.year}", dayfirst=True).date()
    except (ValueError, OverflowError):
        return None
    if parsed > event_start:
        try:
            parsed = parsed.replace(year=event_start.year - 1)
        except ValueError:
            return None
    return parsed


def _deadline_category(evidence: str) -> int:
    """0 = apply-by (application), 1 = registration, 2 = other (submission of a
    poster/essay, notification, accommodation, ...). Lower is more relevant."""
    low = evidence.lower()
    if "application" in low or "apply" in low:
        return 0
    if "registration" in low or "register" in low:
        return 1
    return 2


def _select_deadline(deadlines: list[tuple[date, str]]) -> tuple[date, str] | None:
    """The apply-by deadline. Prefer an application deadline, then a registration
    deadline, else a generic one — so an unrelated late date (e.g. an essay
    submission or poster deadline) never masks the real application deadline.
    Within the chosen category the latest date wins (regular over early-bird)."""
    if not deadlines:
        return None
    best_category = min(_deadline_category(ev) for _, ev in deadlines)
    in_category = [item for item in deadlines if _deadline_category(item[1]) == best_category]
    return max(in_category, key=lambda item: item[0])


def _extract_deadline(text: str) -> date | None:
    chosen = _select_deadline(_all_deadlines(text))
    return chosen[0] if chosen else None
