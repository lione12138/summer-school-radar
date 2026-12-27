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
    r"|\bapplication available online\b"
    r"|\binterviews which may be conducted via telephone or virtually\b"
    r"|\b(?:apply|submitted|pay(?:pal)?) online\b|\bvirtual info(?:rmation)? session\b"
    r"|\b(?:program(?:me)? )?info(?:rmation)? session: held virtually on [^.!?]{1,55}", re.I,
)
# Match only incidental subjects and standalone resources. Keep their
# descriptors so a separate online or hybrid option still vetoes attendance.
_OTHER_RESOURCES = re.compile(
    r"\bremote sensing\b"
    r"|(\bFor more videos, please visit (?:[\w’'-]+ ){1,12})virtual tour\s*\."
    r"|(\bFree video lectures Learn (?:[\w&-]+ ){1,10})online(?= Short lectures [^.]{5,200}watched in any order\b)",
    re.I,
)
_CONFLICT = re.compile(
    r"\b(?:online|virtual(?:ly)?|remote(?:ly)?|webinar|hybrid|blended|distance learning|"
    r"cancel(?:l?ed|lation)|postponed|venue (?:change|tbc)|(?:venue|location) to be (?:confirmed|announced))\b",
    re.I,
)
_DENIAL = re.compile(
    r"\b(?:not|never|no longer|previous(?:ly)?|last year|formerly|optional|possibly|tentative(?:ly)?|"
    r"proposed|planned|cancelled|instead|could|might|may be|subject to|except|only if|past|prior|last summer|"
    r"upon request|if needed|for some participants|where possible|info(?:rmation)? session)\b", re.I,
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
        rf"(?i:\b(?:school|course|programme?) (?:will |to )be held on (?:the )?)"
        rf"(?P<place>{_PLACE} campus)(?: from)? {when}(?=[., ]|$)",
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


def _registered_venue(text: str, period: str, start: date):
    """Connect the named school to a dedicated venue or to its practical teaching site."""
    when = re.escape(period)
    for match in re.finditer(
        r"\b(?:Workshop|Course|School) Location (?:The )?(Training Institute|Summer School|Course)"
        rf" will be held at ({_PLACE} University in {_PLACE})\.", text,
    ):
        if re.search(rf"\b{match[1]} will be offered {when}\b", text):
            yield match, match[2]
    for match in re.finditer(
        rf"\b[A-Z]{{3,10}} {start.year} takes place on {when} at the "
        rf"((?:Study|Research|Training|Conference) Cent(?:er|re) {_CITY})\.", text,
    ):
        yield match, match[1]
    for match in re.finditer(
        rf"(?i:\b(?:summer|winter|spring|autumn) school\b[^.;?!]{{0,80}} from )"
        rf"{when} in ({_PLACE})(?= (?:Closing date|Application deadline)|[.,])", text,
    ):
        if (re.search(r"\bdiscussions at the (?:Villa|Campus|University|Institute|College) \w+ will continue\b", text)
                and re.search(r"\bThe fee covers accommodation and meals during the week\b", text, re.I)):
            yield match, match[1]


def _field_instruction(text: str, period: str):
    """Require classroom teaching AND study visits with local course transport."""
    transport = re.search(
        r"\bincludes tuition[^.;]{0,125}\bstudy visits?, local transport for course activities\b", text, re.I,
    )
    if (f"Date Range {period}" not in text or not transport or _DENIAL.search(transport[0])
            or re.search(r"\bexcludes?\b", transport[0], re.I)):
        return
    for match in re.finditer(
        r"\bHow you will learn (?:participants will learn through )?classroom sessions\b[^.;?!]{0,130}"
        r"\bstudy visits? (?:in|to) [^.;?!]{5,165}\.", text, re.I,
    ):
        yield match, ""


def _lab_placement(text: str, days: int):
    """A placement describes participants' own lab work, distinct from a lab tour or a research topic."""
    for match in re.finditer(
        r"\b(?:students|participants|fellows) (?:are expected to|must|will) work in the (?:lab|laboratory)"
        r" full[- ]time throughout the (\d{1,2})[- ]week program(?:me)?\.", text, re.I,
    ):
        if abs(days - int(match[1]) * 7) <= 3:
            yield match, ""
    for match in re.finditer(
        r"\b(?:Each (?:REU )?(?:student|participant|fellow) will spend the summer working on "
        r"[^.;]{1,90}\bin the lab of their (?:assigned )?(?:faculty )?(?:advisor|mentor)"
        r"|Students accepted into the [^.;]{5,80} will: (?:Gain hands-on research experience: )?"
        r"Work in a faculty mentor['’]s research laboratory and participate in [\w -]{1,45} experiments"
        r"|In a typical week, you spend most of your time conducting hands-on research "
        r"[^.;]{0,65}\bmentor['’]s direction in [\w ]{1,16} lab)\.", text, re.I,
    ):
        yield match, ""
    for match in re.finditer(
        r"\bfull[- ]time hands-on [\w -]{0,45}research this summer\. Work side-by-side with "
        r"[^.;]{10,115} at an? (?:R1 )?research university\.", text, re.I,
    ):
        if re.search(r"\bimmersive training in [\w -]{0,60}(?:labs|laboratories)\b", text, re.I):
            yield match, ""


def _required_commute(text: str, days: int):
    """Tie compulsory attendance to commuting to the research site, not to a travel allowance."""
    notices = list(re.finditer(r"\bAttendance is required for the (\d{1,2})[- ]week duration\b", text, re.I))
    if len(notices) != 1 or abs(days - int(notices[0][1]) * 7) > 3:
        return
    notice = notices[0]
    if not re.match(r"(?:, only apply if you can make this commitment)?\.", text[notice.end():], re.I):
        return
    for match in re.finditer(
        r"\bparticipate in (?:ongoing )?research projects at the ([A-Z]{3,10}) "
        rf"Own transportation and housing arrangements\. \1 is located in ({_PLACE})(?=[,.])", text,
    ):
        if 0 < match.start() - notice.end() <= 650:
            yield match, match[2]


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
    yield from _lab_placement(text, (end - start).days + 1)
    yield from _required_commute(text, (end - start).days + 1)
    for match in re.finditer(
        r"\bstudents work (?:3[5-9]|40) hours per week at one of our [^.;]{2,55} research locations "
        rf"in the ({_PLACE}, [A-Z]{{2}}) area\.", text,
    ):
        yield match, match[1]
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
    if page.stale_if_error:
        return None
    doc = BeautifulSoup(page.html, "html.parser")
    for block in doc.select("nav, footer, aside, script, style, noscript, [hidden]"):
        block.decompose()
    body = doc.select_one('main, [role="main"]')
    # Some site builders emit a short accessibility marker outside the article.
    if body is None or len(body.get_text(strip=True)) < 50:
        body = doc
    text = clean_space(body.get_text(" ") if page.html else page.text)
    mode_text = _OTHER_RESOURCES.sub(r"\1\2 ", text)
    if _CONFLICT.search(_ADMIN.sub(" ", mode_text)) or re.search(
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
        if not cohort:
            matches.extend(_registered_venue(text, period, start))
    if not cohort and page.source.source_type == "research_training_provider":
        matches.extend(_field_instruction(text, period))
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
