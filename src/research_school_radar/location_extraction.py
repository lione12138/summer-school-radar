from __future__ import annotations

from datetime import date
import re

from .date_extraction import _NAMED_DATE, _safe_parse_date
from .utils import clean_space, first_match, sanitize_location


_MONTH_DAY = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?"
_LANGUAGE = r"(?:English|French|German|Spanish|Italian|Chinese|Japanese|Korean|Portuguese|Arabic|Russian)"
HELD_IN = rf"(?:take place|be held) in (?!an? (?:online|virtual)|{_LANGUAGE}\b)"

_SCHOOL_STAY = re.compile(
    r"\b(?:the )?(?:registration|participation|course) fee includes:? [^.!?]{0,150}?"
    r"\b(?:accommodation|lodging) during the (?:(?:summer|winter|autumn|spring|fall) )?(?:school|course)"
    rf"\b[^.!?]{{0,80}}?\bcheck[- ]in:? ({_NAMED_DATE})[,;] check[- ]out:? ({_NAMED_DATE})\b[.]?", re.I,
)
_HOST_CITY = re.compile(
    r"(?i:\b(?:school|course) (?:is|will be) hosted by [^.;]{0,70}\b(?:university|college|institute)\b"
    r"[^.;]{0,200}\. (?:Situated|Located) in )([A-ZÀ-ÖØ-Þ][\w'’-]*(?: [A-ZÀ-ÖØ-Þ][\w'’-]*){0,3})[,\.]"
)


def campus_venue(text: str, dates: str) -> dict:
    """Anchor an institutional venue to the one verified teaching period."""
    name = r"[A-ZÀ-Þ][\w'’–-]+(?: [A-ZÀ-Þ][\w'’–-]+){0,3}"
    venue = re.search(
        r"(?:^|(?<=[.!?]\s))(?i:The (?:summer|winter|spring|autumn|training|doctoral) "
        r"(?:school|course) will (?:take place|be held) at (?:the )?)"
        rf"((?:University of {name}|{name} University), {name}),? from {re.escape(dates)}\s*\.", text,
    )
    if not venue:
        return {}
    if re.search(r"\b(?:location|venue)\s*:|\b(?:take place|be held) (?:at|in)\b|"
                 r"\b(?:online(?! (?:forms?|applications?|registration)\b)|virtual|remote|hybrid|cancelled|postponed)\b",
                 text[:venue.start()] + " " + text[venue.end():], re.I):
        return {"source_conflicts": ["Conflicting location or attendance terms."]}
    return {"location": venue[1], "mode": "in-person", "mode_evidence": venue[0]}


def residential_school(text: str, start: date, end: date) -> dict[str, str]:
    """Require included lodging for the single teaching period and participant activity in the host city."""
    if (re.search(r"\b(?:online|virtual|remote(?:ly)?|hybrid|blended|webinar|optional|venue|location)\b"
                  r"|\b(?:take place|be held) (?:in|at)\b", text, re.I)
            or len(re.findall(r"\bcheck[- ](?:in|out)\b", text, re.I)) != 2):
        return {}
    stay = _SCHOOL_STAY.search(text)
    if not stay or re.search(
        r"\b(?:not|no|extra|additional|without|excluding|except|only|limited|may|subject to|upon request|"
        r"staff|lecturers?|instructors?|speakers?|guests?|if)\b", text[stay.start():stay.start(1)], re.I,
    ):
        return {}
    arrival, departure = _safe_parse_date(stay[1]), _safe_parse_date(stay[2])
    if not (arrival and departure and 0 <= (start - arrival).days <= 1 and 0 <= (departure - end).days <= 1):
        return {}
    cities = _HOST_CITY.findall(text)
    if len(cities) != 1 or not re.search(
        rf"\bparticipants\b[^.!?]{{0,100}}?\b(?:experience|explore|visit) {re.escape(cities[0])}\b", text, re.I,
    ):
        return {}
    return {"location": cities[0], "mode": "in-person", "mode_evidence": stay[0]}


def _extract_location(html: str, text: str, fallback_region: str) -> str:
    location = _html_label_value(html, ["Location", "Venue", "Place"])
    if not location:
        location = _html_heading_location(html)
    if not location:
        location = first_match(
            text,
            [
                r"\b(?:location|venue|place)\s*:\s*([^.;\n]{2,100})",
                r"hosted in\s+([^.;\n]{2,80})",
                rf"(?:will\s+)?{HELD_IN}(.{{2,80}}?)"
                rf"(?=,?\s+(?:from\b|between\s+(?:{_MONTH_DAY}\s+and\s+{_MONTH_DAY}\b|"
                r"\d{1,2}\s*[-–—]\s*\d{1,2}\s+[a-z]+\s+20\d{2}\b))|[.;])",
            ],
        )
    location = _clean_label_value(location)
    if location and location.split()[0].lower() in {"a", "an", "the", "that", "which"}:
        location = ""
    location = sanitize_location(location, fallback="")
    return _public_region_name(location or fallback_region)


def _html_heading_location(html: str) -> str:
    """Location lines embedded below an event date in the same heading."""
    if not html:
        return ""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for heading in soup.find_all(["h1", "h2"]):
        lines = [clean_space(line) for line in heading.get_text("\n").splitlines()]
        lines = [line for line in lines if line]
        date_index = next(
            (
                index
                for index, line in enumerate(lines)
                if re.search(r"\b20\d{2}\b", line) and re.search(r"\b\d{1,2}\b", line)
            ),
            None,
        )
        if date_index is None:
            continue
        values = [line for line in lines[date_index + 1 : date_index + 3] if len(line) <= 100]
        if values:
            return ", ".join(values)
    return ""


def _public_region_name(value: str) -> str:
    return "Europe" if value.strip().lower() == "continental europe" else value


def _html_label_value(html: str, labels: list[str]) -> str:
    if not html:
        return ""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for element in soup(["script", "style", "noscript"]):
        element.decompose()
    # In a timetable, the next cell after the last column heading belongs
    # to the first talk. Keep vertical key/value tables intact.
    for row in soup.select("tr"):
        columns = [clean_space(cell.get_text(" ")).rstrip(":").casefold()
                   for cell in row.find_all("th", recursive=False)]
        if (len(columns) >= 2 and any(re.match(r"^time\b", col) for col in columns)
                and {"location", "venue", "place"}.intersection(columns)):
            row.decompose()
    lines = [clean_space(line) for line in soup.get_text("\n").splitlines()]
    lines = [line for line in lines if line]
    normalized_labels = {label.lower() for label in labels}
    stop_labels = {
        "date",
        "dates",
        "date & time",
        "date and time",
        "time",
        "contact",
        "contacts",
        "organizer",
        "organiser",
        "agenda",
        "application",
        "deadline",
        "fee",
        "fees",
        "funding",
        "financial support",
        "financial aid",
        "scholarships",
        # Sibling fields in an info block — never part of the location value.
        "course fee",
        "course fees",
        "cost",
        "costs",
        "price",
        "tuition",
        "credits",
        "ects",
        "level",
        "language",
        "format",
        "duration",
        "registration",
        "type",
        "study load",
        "more information",
        "read more",
    }
    for index, line in enumerate(lines):
        lowered = line.rstrip(":").lower()
        if lowered not in normalized_labels:
            continue
        values: list[str] = []
        for candidate in lines[index + 1 : index + 4]:
            candidate_lower = candidate.rstrip(":").lower()
            if candidate_lower in stop_labels or candidate_lower in normalized_labels:
                break
            values.append(candidate)
            if len(" ".join(values)) >= 8:
                break
        return _clean_label_value(" ".join(values))
    return ""


def _clean_label_value(value: str) -> str:
    value = clean_space(value).lstrip(": ")
    if not value or re.match(r"^(?:situated|located)\s+(?:between|near|within)\b", value, re.I):
        return ""
    stop_patterns = [
        r"\b(?:duration|organi[sz]ed by|organi[sz]ers?|credits|course period)\s*:",
        rf"\s+{_NAMED_DATE},?\s+\d{{1,2}}:\d{{2}}\b",
        r"\bTime\s*:",
        r"\bDate\s*&\s*Time\b",
        r"\bDate\s+and\s+Time\b",
        r"\bContact\b",
        r"\bAgenda\b",
        r"\bApplication\b",
        r"\bDeadline\b",
        r"\bFunding\b",
    ]
    for pattern in stop_patterns:
        match = re.search(pattern, value, flags=re.IGNORECASE)
        if match:
            value = value[: match.start()]
    return clean_space(value).rstrip(" ,;&")


