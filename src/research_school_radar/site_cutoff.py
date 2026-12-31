"""Read a clock only from a dated, official student application quotation."""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .deadline_clock import _CLOCK, _RECEIPT, _day_pattern, _period_pattern
from .edition_links import _usable
from .models import Candidate
from .site_evidence import _official_evidence

_US = {"pt": "Los_Angeles", "pacific time": "Los_Angeles", "et": "New_York",
       "eastern time": "New_York", "central time": "Chicago", "mountain time": "Denver"}
_FIXED = {"jst": 9, "japan standard time": 9, "utc": 0, "gmt": 0, "mst": -7, "cet": 1, "cest": 2}
_ZONE = r"(?P<zone>[(]?[a-z]+(?: standard)?(?: time)?[)]?)(?: [(](?P<region>Europe/Brussels)[)])?"
_OPEN_DATE = r"[A-Za-z]{3,9}\.? \d{1,2},? 20\d\d"


def _match(quote: str, day: date, url: str, candidate: Candidate) -> re.Match | None:
    date_text = _day_pattern(day)
    # Consume the entire sentence so another cohort, priority round, or funding
    # deadline cannot silently supply the clock for general admission.
    headings = (
        r"(?:application|registration) deadline:?",
        rf"(?:{_RECEIPT})?application deadline, which is",
        r"(?:the )?deadline for submitting the applications is",
        r"(?:the )?deadline to apply is",
        r"(?:the )?online application is due by",
        r"applications (?:must be submitted in the online system by|close on|are due by)",
        rf"application window:? {_OPEN_DATE} [-–]",
    )
    patterns = [
        rf"(?:{'|'.join(headings)}) ?{date_text},? (?:at |by |@ )?{_CLOCK} {_ZONE}",
        rf"application deadline: {date_text} \({_CLOCK}, U\.S\. (?=Pacific Standard Time\)){_ZONE}\)",
        rf"(?:application deadline:?|(?:the )?online application system will open on {_OPEN_DATE}"
        rf" and will close at) {_CLOCK} on {date_text} {_ZONE}",
        rf"applications(?:, unofficial transcripts and letters of recommendation)? are due"
        rf"(?: electronically)? by {_CLOCK} {_ZONE} {date_text}",
    ]
    if candidate.application_opens and candidate.application_opens < day:
        patterns.append(rf"{_period_pattern(candidate.application_opens, day)} (?=\(JST\)){_ZONE}")
    # A bare numeric date is ambiguous. Only match a complete US portal
    # window at the quoted award URL and compare its end to the audited day.
    if url == candidate.application_link and re.fullmatch(r"https://etap\.nsf\.gov/award/\d+/opportunity/\d+/?", url):
        window = re.fullmatch(rf"Application Window (?P<start>\d\d/\d\d/20\d\d) [-–] "
                              rf"{day:%m/%d/%Y} {_CLOCK} {_ZONE}", quote, re.ASCII | re.I)
        if window:
            try:
                opened = datetime.strptime(window["start"], "%m/%d/%Y").date()
            except ValueError:
                return None
            if opened < day and candidate.application_opens in (None, opened):
                return window
    # The date extractor keeps a yearless clock only with an adjacent
    # next-day review or an application intro naming the summer cohort.
    if (candidate.source_layer == "1" and candidate.programme_key and candidate.start_date
            and candidate.start_date.year == day.year and day < candidate.start_date):
        short = _day_pattern(day, year=False)
        patterns.extend((
            rf"Applications will close on {short} at {_CLOCK} {_ZONE}\. … "
            rf"The application review will begin on {_day_pattern(day + timedelta(days=1))}",
            rf"Apply now for the Summer {day.year} program\. We are accepting applications through "
            rf"{short} at {_CLOCK} {_ZONE}",
        ))
    for pattern in patterns:
        if match := re.fullmatch(pattern, quote, re.I | re.ASCII):
            return match
    return None


def _clock(value: str) -> time:
    plain = value.lower().replace(".", "").replace(" ", "")
    if plain == "noon":
        return time(12)
    if plain.endswith("hrs"):
        return time(int(plain[:2]), int(plain[2:4]))
    hour, _, minute = plain.removesuffix("am").removesuffix("pm").partition(":")
    h = int(hour)
    if plain.endswith(("am", "pm")):
        h = h % 12 + (12 if plain.endswith("pm") else 0)
    return time(h, int(minute or 0))


def _resolve(match: re.Match, day: date, host: str, location: str = "") -> dict[str, str] | None:
    raw = match["zone"].lower()
    if raw.startswith("(") != raw.endswith(")"):
        return None
    zone = raw.strip("()")
    local = datetime.combine(day, _clock(match["clock"]))
    if match["region"] and zone not in {"cet", "cest"}:
        return None
    if zone in _US and host.endswith((".edu", ".gov")):
        local = local.replace(tzinfo=ZoneInfo("America/" + _US[zone]))
    elif zone == "pacific standard time" and host.endswith((".edu", ".gov")):
        local = local.replace(tzinfo=ZoneInfo("America/Los_Angeles"))
        if local.tzname() != "PST":
            return None
        zone = "pst"
    elif zone in {"est", "edt", "cst", "cdt"}:
        # These abbreviations also occur outside North America. A course
        # venue can disambiguate an explicit label but never supply one.
        eastern = zone.startswith("e")
        us_state = "NY|New York|MA|Massachusetts|NJ|New Jersey" if eastern else "TX|Texas|IL|Illinois|WI|Wisconsin"
        named_venue = re.fullmatch(rf"[\w' .-]+, (?:{us_state})(?:, (?:USA|United States))?", location)
        if not (eastern and host.endswith((".edu", ".gov"))
                or named_venue and host.endswith((".edu", ".gov", ".org"))):
            return None
        local = local.replace(tzinfo=ZoneInfo("America/New_York" if eastern else "America/Chicago"))
        if local.tzname() != zone.upper():
            return None
    elif zone in {"cet", "cest"}:
        local = local.replace(tzinfo=ZoneInfo("Europe/Brussels"))
        if local.utcoffset() != timedelta(hours=_FIXED[zone]):
            return None
    elif zone in _FIXED:
        local = local.replace(tzinfo=timezone(timedelta(hours=_FIXED[zone])))
    else:
        return None
    if local.utcoffset() != local.replace(fold=1).utcoffset():
        return None  # Includes nonexistent and repeated local times.
    label = {"japan standard time": "JST", **{k: k.title() for k in _US if " " in k}}
    return {
        "utc": local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "official": local.strftime("%H:%M ") + label.get(zone, zone.upper()),
        "beijing": local.astimezone(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M"),
    }


def _window_clock(quote: str, day: date, host: str, opened: date | None = None) -> dict[str, str] | None:
    """A shared window needs both clocks, the same zone and two ordered, dated endpoints."""
    from .date_extraction import _safe_parse_date
    parts = re.fullmatch(rf"Application Period:? (\w+, ({_OPEN_DATE}), .+?)\s*[-–—]\s*(\w+, .+)", quote, re.ASCII | re.I)
    if not parts or not (start := _safe_parse_date(parts[2])) or start >= day or opened not in (None, start):
        return None
    first, last = (re.fullmatch(rf"{_day_pattern(d)}, {_CLOCK} {_ZONE}", label, re.ASCII | re.I)
                   for label, d in ((parts[1], start), (parts[3], day)))
    if not first or not last or first["zone"].lower() != last["zone"].lower() or not _resolve(first, start, host):
        return None
    return _resolve(last, day, host)


def shared_session_clock(item: dict, evidence: dict) -> bool:
    """Validate the rendered API against the visible window, independently of the card."""
    quote, url = evidence.get("text", ""), evidence.get("url", "")
    sessions = item.get("sessions", [])
    deadline = item.get("application_deadline")
    if (not deadline or not quote or len(quote) > 240 or not _usable(url) or url != item.get("application_url")
            or urlsplit(url).hostname != urlsplit(item.get("source_url", "")).hostname
            or len(sessions) < 2 or any(s.get("application_deadline") != deadline
                                        or (s.get("start_date") or "") <= deadline for s in sessions)):
        return False
    try:
        clock = _window_clock(quote, date.fromisoformat(deadline), urlsplit(url).hostname or "")
    except (ValueError, ZoneInfoNotFoundError):
        return False
    return bool(clock and clock == item.get("application_cutoff"))


def application_cutoff(
    candidate: Candidate, evidence: dict[str, dict[str, str]] | None = None,
) -> dict[str, str] | None:
    day = candidate.deadline
    if (not day or candidate.deadline_status != "open" or candidate.source_conflicts or candidate.is_past
            or candidate.source_layer == "discovery" and not candidate.discovery_verified):
        return None
    quote = candidate.deadline_evidence.strip()
    if not quote or len(quote) > 240 or not re.search(r"\d:\d|[ap]\.?m\b|hrs\b|noon\b", quote, re.I):
        return None
    evidence = _official_evidence(candidate) if evidence is None else evidence
    item = evidence.get("deadline", {})
    url = item.get("url", "")
    if item.get("text") != quote or not _usable(url) or not _usable(candidate.source_url):
        return None
    host = urlsplit(url).hostname
    if not host or (host != urlsplit(candidate.source_url).hostname and url != candidate.application_link):
        return None
    try:
        if candidate.sessions:
            if (candidate.source_layer != "1" or not candidate.programme_key or len(candidate.sessions) < 2
                    or not candidate.application_opens or candidate.opening_evidence != quote
                    or candidate.evidence_sources.get("opening_evidence") != url
                    or candidate.application_link != url or host != urlsplit(candidate.source_url).hostname
                    or any(s.application_deadline != day or s.start_date <= day for s in candidate.sessions)):
                return None
            return _window_clock(quote, day, host, candidate.application_opens)
        match = _match(" ".join(quote.split()).removesuffix("."), day, url, candidate)
        return _resolve(match, day, host, candidate.location) if match else None
    except ZoneInfoNotFoundError:
        return None
