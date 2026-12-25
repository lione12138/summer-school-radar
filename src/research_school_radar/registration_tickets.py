"""Keep a physical registration offer separate from a later virtual ticket."""
from datetime import date
import re
from urllib.parse import urlsplit

from dateutil import parser as date_parser

from .date_extraction import (
    _all_deadlines, _date_ranges, _jsonld_date, _jsonld_event_nodes, _jsonld_location, _safe_parse_date,
)
from .evidence import document_key
from .models import Page
from .programme_scope import PROGRAMME_RE
from .urls import safe_external_url
from .utils import clean_space


DAY_MONTH = r"(?:[A-Z][a-z]+\s+\d{1,2}(?:st|nd|rd|th)?|\d{1,2}(?:st|nd|rd|th)?\s+[A-Z][a-z]+)"
_DATE = rf"{DAY_MONTH},?\s+20\d{{2}}"
_PRICE = r"(?:€|EUR)\s*(?P<fee>\d+(?:[.,]\d{1,2})?)"
_PHYSICAL = re.compile(
    rf"\b(?:late|regular|in[- ]person|on[- ]?site) registration\s*:?\s*{_PRICE}\s+"
    rf"(?:until|through|(?P<opening>{_DATE})\s*(?:[-–—]|to))\s*(?P<deadline>{_DATE})", re.I,
)
VIRTUAL_TICKET = re.compile(
    rf"\b(?:virtual|online)\s+(?:participation|attendance|ticket)\b(?:\s*:?\s*{_PRICE})?"
    rf"(?:\s+(?:registration )?(?:until|through|deadline:?)\s+(?P<deadline>{_DATE}))?", re.I,
)


def physical_registration(text: str) -> tuple[date, float, str] | None:
    """Read fee and cutoff from the same non-virtual ticket row."""
    offers = []
    for match in _PHYSICAL.finditer(clean_space(text)):
        try:
            deadline = date_parser.parse(match["deadline"]).date()
            offers.append((deadline, float(match["fee"].replace(",", ".")), match[0]))
        except (ValueError, OverflowError):
            continue
    return max(offers, default=None)


_SCHEDULE = re.compile(
    rf"\b(?P<dates>start date\s*:?\s*(?P<start>{_DATE})\s+end date\s*:?\s*(?P<end>{_DATE}))"
    rf"\s+location\s*:?\s*(?P<place>[^:;]{{3,90}}?)\s+registration fees\s*:?\s*"
    rf"(?P<early>early(?:[- ]bird)? registration\s*:?\s*{_PRICE}\s+until\s+(?P<cutoff>{_DATE}))\s+", re.I,
)
_AMBIGUOUS = re.compile(
    r"\b(?:fully online|(?:online|virtual)[- ]only|postponed|cancelled|canceled|rescheduled|sold out|"
    r"(?:session|track)\s+(?:\d+|[A-Z])|(?:multiple|separate|two) (?:sessions|tracks))\b"
    r"|(?:registration|fee|ticket)\s*:?\s*(?:[£$]|(?!EUR)[A-Z]{3}\s+)\d", re.I,
)


def _confirmed_event(page: Page, start: date, end: date, place: str) -> bool:
    """Related event nodes are safe to ignore only when separately identified."""
    url = document_key(page.url)
    target = urlsplit(url)
    events = {}
    for node in _jsonld_event_nodes(page.html):
        key = document_key(safe_external_url(node.get("url")))
        parts = urlsplit(key)
        if (parts.scheme != "https" or parts.netloc != target.netloc or parts.username is not None
                or parts.fragment or key in events or not node.get("name")):
            return False
        if key != url and parts.path.rstrip("/") == target.path.rstrip("/"):
            return False
        if (key == url) != (clean_space(str(node["name"])).casefold() == page.title.casefold()):
            return False
        if any(isinstance(node.get(k), list) for k in ("startDate", "endDate", "location")):
            return False
        if (key == url) != ((_jsonld_date(node.get("startDate")), _jsonld_date(node.get("endDate"))) == (start, end)):
            return False
        events[key] = node
    event = events.get(url, {})
    return bool(
        not any(event.get(k) for k in ("subEvent", "subEvents", "eventSchedule"))
        and event.get("eventStatus") == "https://schema.org/EventScheduled"
        and event.get("eventAttendanceMode") in (
            "https://schema.org/OfflineEventAttendanceMode", "https://schema.org/MixedEventAttendanceMode",
        )
        and (", " + _jsonld_location(event.get("location"))).endswith(", " + place)
    )


def discovery_tickets(page: Page) -> dict:
    """Require a single visible schedule and adjacent early, regular and virtual rows."""
    text = page.text
    remote = list(VIRTUAL_TICKET.finditer(text))
    if not remote or not any(m["fee"] or m["deadline"] or re.search(
            r"\b(?:free|registration)\b|€|\bEUR\b", text[m.end():m.end() + 70], re.I) for m in remote):
        return {}
    # A remote price or later deadline must never become the fallback.
    blocked = {"deadline": None, "fee": "", "fee_eur": None,
               "source_conflicts": ["Cannot verify a separate on-site registration offer."]}
    matches = list(_SCHEDULE.finditer(text))
    if (len(matches) != 1 or len(remote) != 1 or not all(remote[0].groups())
            or len(_PHYSICAL.findall(text)) != 1 or len(re.findall(_PRICE, text, re.I)) != 3
            or len(re.findall(r"\b(?:start|end) date\b", text, re.I)) != 2
            or not PROGRAMME_RE.search(page.title) or page.title not in text or _AMBIGUOUS.search(text)):
        return blocked
    schedule = matches[0]
    regular = _PHYSICAL.fullmatch(text[schedule.end():remote[0].start()].strip())
    if not regular or not (offer := physical_registration(regular[0])):
        return blocked
    deadline, fee, evidence = offer
    start, end = _safe_parse_date(schedule["start"]), _safe_parse_date(schedule["end"])
    early = _safe_parse_date(schedule["cutoff"])
    opening = _safe_parse_date(regular["opening"]) if regular["opening"] else None
    if not (start and end and early and early < deadline <= start <= end
            and (not regular["opening"] or opening and early < opening <= deadline)
            and _safe_parse_date(remote[0]["deadline"]) and float(schedule["fee"].replace(",", ".")) <= fee
            and re.findall(r"\b20\d{2}\b", page.title) == [str(start.year)]
            and _confirmed_event(page, start, end, schedule["place"])):
        return blocked
    rest = text[:schedule.start()] + " " + text[remote[0].end():]
    if (_all_deadlines(rest, start)
            or any(span[:2] != (start, end) for span in _date_ranges(rest.replace(", ", " ")))):
        return blocked
    return {
        "start_date": start, "end_date": end, "duration_evidence": schedule["dates"],
        "mode": "hybrid", "location": schedule["place"],
        "mode_evidence": text[schedule.start():remote[0].end()],
        "deadline": deadline, "deadline_evidence": evidence,
        "fee": f"EUR {fee:g} (in-person)", "fee_eur": fee,
        "fee_evidence": text[schedule.start("early"):remote[0].start()].strip(),
    }
