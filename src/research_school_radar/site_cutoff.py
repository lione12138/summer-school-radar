"""Read a clock only from an explicit, single-edition official deadline quote."""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .edition_links import _usable
from .models import Candidate
from .site_evidence import _official_evidence

_MONTHS = "January February March April May June July August September October November December".split()
_WEEKDAYS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()
_CLOCK = r"(?P<clock>noon|(?:[01]?\d|2[0-3]):[0-5]\d|(?:[01]\d|2[0-3])[0-5]\dhrs|(?:0?[1-9]|1[0-2])(?::[0-5]\d)? ?[ap]\.?m\.?)"
_US = {"pt": "Los_Angeles", "pacific time": "Los_Angeles", "et": "New_York",
       "eastern time": "New_York", "central time": "Chicago", "mountain time": "Denver"}
_FIXED = {"jst": 9, "japan standard time": 9, "utc": 0, "gmt": 0, "mst": -7, "cet": 1, "cest": 2}
_ZONE = r"(?P<zone>[(]?[a-z]+(?: standard)?(?: time)?[)]?)(?: [(](?P<region>Europe/Brussels)[)])?"
_OPEN_DATE = r"[A-Za-z]{3,9}\.? \d{1,2},? 20\d\d"


def _day_pattern(day: date) -> str:
    month = _MONTHS[day.month - 1]
    name = rf"(?:{month}|{month[:3]}\.?)"
    number = f"{day.day:02d}" if day.day >= 10 else f"0?{day.day}"
    weekday = _WEEKDAYS[day.weekday()]
    return rf"(?:{weekday},? )?(?:{number} {name} |{name} {number},? ){day.year}"


def _match(quote: str, day: date) -> re.Match | None:
    date_text = _day_pattern(day)
    # Consume the entire sentence so another cohort, priority round, or funding
    # deadline cannot silently supply the clock for general admission.
    headings = (
        r"(?:application|registration) deadline:?",
        r"(?:the )?deadline to apply is",
        r"(?:the )?online application is due by",
        r"applications (?:must be submitted in the online system by|close on|are due by)",
        rf"application window:? {_OPEN_DATE} [-–]",
    )
    patterns = (
        rf"(?:{'|'.join(headings)}) ?{date_text},? (?:at |@ )?{_CLOCK} {_ZONE}",
        rf"(?:application deadline:?|(?:the )?online application system will open on {_OPEN_DATE}"
        rf" and will close at) {_CLOCK} on {date_text} {_ZONE}",
        rf"applications(?:, unofficial transcripts and letters of recommendation)? are due"
        rf"(?: electronically)? by {_CLOCK} {_ZONE} {date_text}",
    )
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


def _resolve(match: re.Match, day: date, host: str) -> dict[str, str] | None:
    raw = match["zone"].lower()
    if raw.startswith("(") != raw.endswith(")"):
        return None
    zone = raw.strip("()")
    local = datetime.combine(day, _clock(match["clock"]))
    if match["region"] and zone not in {"cet", "cest"}:
        return None
    if zone in _US and host.endswith((".edu", ".gov")):
        local = local.replace(tzinfo=ZoneInfo("America/" + _US[zone]))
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


def application_cutoff(
    candidate: Candidate, evidence: dict[str, dict[str, str]] | None = None,
) -> dict[str, str] | None:
    day = candidate.deadline
    if (not day or candidate.deadline_status != "open" or candidate.sessions or candidate.is_past
            or candidate.source_layer == "discovery" and not candidate.discovery_verified):
        return None
    quote = candidate.deadline_evidence.strip()
    if not quote or len(quote) > 240 or not re.search(r"\d:\d|[ap]\.?m\b|hrs\b|noon\b", quote, re.I):
        return None
    match = _match(" ".join(quote.split()).removesuffix("."), day)
    if not match:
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
        return _resolve(match, day, host)
    except ZoneInfoNotFoundError:
        return None
