"""Evidence for attendance on a dated official programme page."""

from __future__ import annotations

from datetime import date, timedelta
import re

from bs4 import BeautifulSoup

from .date_extraction import _safe_parse_date
from .models import Page
from .utils import clean_space, sanitize_location

_WORD = r"[A-ZÀ-ÖØ-Þ][\w’'-]*"
_PLACE = rf"{_WORD}(?: (?:de |of |la )?{_WORD}){{0,3}}"
_CITY = rf"{_PLACE}, {_PLACE}(?:, {_PLACE})?"
# Strip only administrative uses of 'online'. A course that starts online,
# optional remote participation and alternate teaching formats still veto.
_ADMIN = re.compile(
    r"\bonline (?:application|registration|payment|submission|form|portal)s?\b"
    r"|\b(?:apply|submitted|pay(?:pal)?) online\b|\bvirtual info(?:rmation)? session\b"
    r"|\b(?:program(?:me)? )?info(?:rmation)? session: held virtually on [^.!?]{1,55}", re.I,
)
_CONFLICT = re.compile(
    r"\b(?:online|virtual(?:ly)?|remote(?:ly)?|webinar|hybrid|blended|distance learning|"
    r"cancel(?:l?ed|lation)|postponed|venue (?:change|tbc)|(?:venue|location) to be (?:confirmed|announced))\b",
    re.I,
)
_DENIAL = re.compile(
    r"\b(?:not|never|no longer|previous(?:ly)?|last year|formerly|optional|possibly|tentative(?:ly)?|"
    r"proposed|planned|cancelled|instead|could|might|may be|subject to|except|only if|past|prior|last summer|"
    r"upon request|if needed|for some participants|where possible)\b", re.I,
)


def _event_room(doc: BeautifulSoup, start: date, end: date) -> tuple[str, str] | None:
    """Bind a room and address to the same structured event and both calendar endpoints."""
    events = doc.select(".conferenceDetails")
    if len(events) != 1:
        return None
    event = events[0]
    for field, expected in (("date_start", start), ("date_end", end)):
        labels = event.select(f".{field} .datetime")
        if len(labels) != 1:
            return None
        stamp = labels[0].get_text(strip=True)
        if not re.fullmatch(r"\d{1,2} [A-Za-z]{3,9} \d{4}", stamp) or _safe_parse_date(stamp) != expected:
            return None
    places = event.select(".info_line.location")
    if len(places) != 1:
        return None
    venue = places[0]
    room, address = venue.select_one(".room"), venue.select_one(".address")
    if not room or not address or not re.search(
        r"\b(?:lecture hall|auditorium|classroom|seminar room|laboratory|lecture theatre)\b",
        room.get_text(" "), re.I,
    ):
        return None
    city = re.search(rf"\b\d{{4,6}} ({_PLACE}) \(({_PLACE})\)$", clean_space(address.get_text(" ")))
    quote = clean_space(venue.get_text(" "))
    if not city or re.search(r"\b(?:tba|tbc|provisional|unconfirmed|unavailable|closed)\b", quote, re.I):
        return None
    return f"{city[1]}, {city[2]}", quote


def _school_places(text: str, period: str):
    """Require a teaching clause, a place and the selected date range together."""
    when = re.escape(period)
    patterns = (
        rf"(?i:\b(?:school|course|programme?)\b[^.;!?]{{0,90}}?\bheld in )(?P<place>{_CITY}),? from {when}",
        rf"(?i:\bhosted at )(?P<place>{_PLACE} (?:University|Institute|College) in {_CITY}),? from {when}, "
        r"(?i:the (?:summer |winter |spring |training )?(?:school|course|programme?))\b",
        rf"(?i:\b(?:course|school) will be held at (?:the )?[^.;!?]{{2,90}}\b(?:facility|campus|laboratory|"
        rf"university|institute)\b[^.;!?]{{0,35}} in )(?P<place>{_CITY}),? from {when}",
        rf"(?i:\bwelcome (?:early-career )?(?:participants|students|researchers|scientists) to )"
        rf"(?P<place>{_PLACE}) from {when} at (?:the )?[^.;!?]{{0,135}}\b(?:Campus|Laboratory|University)\b",
    )
    for pattern in patterns:
        for match in re.finditer(pattern, text):
            yield match, match["place"]


def _residential_period(text: str, start: date, end: date):
    """Use two-sided travel arrangements tied to the stay, never a stipend by itself."""
    for match in re.finditer(
        rf"\b(?:provide|receive) (?:free )?(?:housing|accommodations?) [^.?!;]{{0,45}}\bcampus "
        rf"(?:housing|apartments?|lodging)\b[^.?!;]{{0,45}}\btravel to and from ({_PLACE}) "
        r"at the beginning and end of the (?:program(?:me)?|summer)\.", text,
    ):
        yield match, match[1]
    for match in re.finditer(
        r"\bParticipants will receive (?:free )?accommodations? in on-campus [^.?!;]{1,50} apartments\b"
        r"[^.?!;]{0,180}\. (?:Each participant [^.?!;]{0,130}\. )?Each participant will receive "
        r"reimbursement [^.?!;]{0,55} travel expenses to and from the summer program(?:me)?\.", text, re.I,
    ):
        yield match, ""
    # A pair of arrival/departure days bracketing the entire research period
    # is stronger than a day trip or a single optional welcome event.
    trip = r"(\w+), (\d{1,2} [A-Za-z]+)"
    for match in re.finditer(
        rf"\bTravel days of {trip} and {trip}\b[^;]{{0,270}}\b(?:begin work|work) in "
        r"(?:your|the) mentor['’]s lab(?:oratory)?\b", text, re.I,
    ):
        arrival, departure = start - timedelta(days=1), end + timedelta(days=1)
        if all(_safe_parse_date(f"{day} {expected.year}") == expected
               and weekday.lower() == expected.strftime("%A").lower()
               for weekday, day, expected in ((match[1], match[2], arrival), (match[3], match[4], departure))):
            yield match, ""


def _programme_places(text: str, start: date, end: date, cohort: bool):
    """These clauses also require a single, dated, registered programme."""
    if not cohort:
        for match in re.finditer(
            rf"(?i:\b(?:school|course) will be held on campus in )({_PLACE})(?=,|[.;])", text
        ):
            yield match, match[1]
        return
    yield from _residential_period(text, start, end)
    # An allowance, a campus address, or housing availability alone does
    # not establish that participants conduct their research on site.
    for match in re.finditer(
        r"\b(?:on[- ]campus housing is (?:included and )?required(?=[.;])"
        r"|full[- ]time,? on[- ]campus (?:laboratory |lab )?research and program(?:me)? activities\b"
        r"|students will be placed in the lab of [^.;]{1,70} at one of the \w+ partner universities\b)", text, re.I,
    ):
        if "placed in the lab" in match[0].lower() and not re.search(
            r"transportation to the university\b", text[match.end():match.end()+480], re.I,
        ):
            continue
        yield match, ""
    for match in re.finditer(
        rf"\b(\d{{1,2}})[- ](?:week|Week) summer research program(?:me)? in ({_CITY})\.", text,
    ):
        if abs((end - start).days + 1 - int(match[1]) * 7) <= 2:
            yield match, match[2]
    for match in re.finditer(
        rf"\btravel expenses to/from ({_PLACE})\. Students will be housed with [^.]{{1,120}}?\.", text
    ):
        if "summer research program" in match[0].lower():
            yield match, match[1]


def onsite_evidence(
    page: Page, start: date, end: date, period: str, *, cohort: bool,
) -> tuple[str, str] | None:
    """Return the location, if stated, and a verbatim quote. Never infer from a host's address."""
    doc = BeautifulSoup(page.html, "html.parser")
    for block in doc.select("nav, footer, aside, script, style, noscript, [hidden]"):
        block.decompose()
    body = doc.select_one('main, [role="main"]')
    # Some site builders emit a short accessibility marker outside the article.
    if body is None or len(body.get_text(strip=True)) < 50:
        body = doc
    text = clean_space(body.get_text(" ") if page.html else page.text)
    if _CONFLICT.search(_ADMIN.sub(" ", text)) or re.search(
        r"\b(?:not required|no requirement) to (?:attend|travel|relocate|live)"
        r"|\b(?:may|can) (?:also )?(?:attend|participate|work) from home\b", text, re.I,
    ):
        return None
    if doc.select_one(".conferenceDetails"):
        room = _event_room(doc, start, end)
        return room if room and room[1] in page.text else None
    if not period or period not in text or str(start.year) not in period:
        return None
    matches = list(_school_places(text, period))
    if page.source.programme_key:
        matches.extend(_programme_places(text, start, end, cohort))
    if not matches or len({place for _, place in matches if place}) > 1:
        return None
    for match, place in matches:
        context = text[max(0, match.start()-64):match.start()].rsplit(".", 1)[-1] + match[0]
        after = text[match.end():match.end()+45]
        if re.match(r"(?:,? (?:but|unless|only for|except|instead|if|or|is optional))\b", after, re.I):
            return None
        # A proximity description ("not far from ...") does not negate housing.
        context = re.sub(r"\bnot (?:too )?far from\b", "", context, flags=re.I)
        if _DENIAL.search(context) or match[0] not in page.text:
            return None
        if any(int(y) != start.year for y in re.findall(r"\b20\d{2}\b", context)):
            return None
        if place and (sanitize_location(place) != place or re.search(
            r"\b(?:English|French|German|Spanish|Portuguese|TBD|TBC)\b", place
        )):
            return None
    chosen, location = next(((m, place) for m, place in matches if place), matches[0])
    return location, chosen[0]
