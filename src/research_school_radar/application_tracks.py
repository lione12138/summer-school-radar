"""Split explicitly named eligibility sections on one official application page."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .date_extraction import _NAMED_DATE, _all_deadlines, _date_ranges, _safe_parse_date
from .edition_links import _usable, _words
from .models import Page
from .programme_scope import PROGRAMME_RE
from .utils import clean_space


@dataclass(frozen=True, slots=True)
class ApplicationTrack:
    name: str
    heading: str
    start_date: date
    end_date: date
    deadline: date
    deadline_evidence: str
    duration_evidence: str
    eligibility: str
    eligibility_evidence: tuple[str, ...]
    application_url: str
    application_evidence: str
    instructions: str
    opening_date: date | None
    opening_evidence: str


_TRACK = re.compile(r"([\w][\w &’'-]{2,60}?)\s+[—–-]\s+(?:am I eligible\?|eligibility(?: criteria)?)", re.I)
_OPEN = re.compile(rf"\b(?:the portal opens for applications on|applications open:?) ({_NAMED_DATE})", re.I)
_CLOSE = re.compile(
    rf"\b(?:applications must be submitted (?:in the online system )?by|application deadline:|applications close:?) "
    rf"({_NAMED_DATE})(?: at \d{{1,4}}(?::\d\d)?\s*(?:am|pm|hrs)?(?: \([A-Z]+\))?)?", re.I,
)
_ATTENDANCE = re.compile(r"\b(?:full attendance is (?:a firm requirement|mandatory|required)|"
                         r"(?:required|mandatory) attendance)\s*:\s*", re.I)
_CRITERIA = re.compile(
    r"\b(?:still (?:be )?enrolled|must (?:be|remain) enrolled|university study|your degree must|"
    r"(?:open only|only open) to|"
    r"requires? at least [^.]*experience|prior [^.]*experience is (?:not )?required|"
    r"limited research infrastructure|limited professional networks)\b", re.I,
)
_HEADING = re.compile(r"h[1-6]")


def has_track_sections(page: Page) -> bool:
    """Even an incomplete multi-route form must not become one generic row."""
    if not re.search(r"[—–-]\s+(?:am I eligible\?|eligibility\b)", page.text, re.I):
        return False
    soup = BeautifulSoup(page.html, "html.parser")
    return sum(bool(_TRACK.fullmatch(clean_space(h.get_text(" ")))) for h in soup.find_all(_HEADING)) > 1


def _eligibility(body: str, others: list[str]) -> tuple[str, ...]:
    """Preserve whole admission clauses. Ignore advice referring to another track."""
    admissions = re.split(r"\b(?:what documents|which documents|required documents)\b",
                          body, maxsplit=1, flags=re.I)[0]
    claims = []
    for line in re.split(r"(?<=[.!?])\s+", admissions):
        if not _CRITERIA.search(line):
            continue
        if len(line) > 350 or any(name.casefold() in line.casefold() for name in others):
            return ()
        claims.append(line)
    joined = " ".join(claims)
    if (not re.search(r"\b(?:university study|enrolled)\b", joined, re.I)
            or ("country requirement" in admissions.lower() and "countries" not in joined.lower())
            or ("research experience" in admissions.lower() and "experience" not in joined.lower())
            or len(joined) > 950):
        return ()
    return tuple(claims)


def _eligibility_text(claims: tuple[str, ...]) -> str:
    """Reference a long country list without copying it into the summary."""
    return re.sub(r"\bin\s*,?\s*one of the following countries[.:]",
                  "in one of the countries listed on the application page.", " ".join(claims), flags=re.I)


def _forms(root, page: Page, names: list[str], year: str) -> dict[str, tuple[str, str, str]]:
    """Bind a visible named form to its matching heading, independent of order."""
    forms = {}
    headings = [h for h in root.find_all(_HEADING) if re.search(r" application link$", clean_space(h.get_text(" ")), re.I)]
    if len(headings) != len(names):
        return {}
    for h in headings:
        heading = clean_space(h.get_text(" "))
        name = heading[:-len(" Application Link")]
        if name not in names or name in forms or page.text.count(heading) != 1:
            return {}
        anchors = [a for a in root.select("a[href]") if _words(a.get_text(" ")) == _words(name + " Link")]
        if len(anchors) != 1:
            return {}
        a = anchors[0]
        line = clean_space((a.find_parent("p") or a).get_text(" "))
        if (a.find_previous(_HEADING) is not h or a.has_attr("hidden") or a.find_parent(hidden=True)
                or a.get("aria-hidden") == "true" or a.find_parent(attrs={"aria-hidden": "true"})
                or any(n != name and n in line for n in names)
                or len(line) > 250 or line not in page.text.partition(heading)[2]):
            return {}
        try:
            url = urljoin(page.url, a["href"])
        except ValueError:
            return {}
        if (not _usable(url) or not re.search(r"\.[A-Za-z]{2,}$", urlsplit(url).hostname or "")
                or not urlsplit(url).path.strip("/") or url.rstrip("/") == page.url.rstrip("/")
                or any(y != year for y in re.findall(r"(?<!\d)20\d{2}(?!\d)", url))):
            return {}
        start = page.text.index(heading)
        end = page.text.index(line, start + len(heading)) + len(line)
        instructions = page.text[start:end]
        if len(instructions) > 1000 or any(n != name and _words(n) in _words(instructions) for n in names):
            return {}
        forms[name] = url, line, instructions
    if len({url.rstrip("/") for url, *_ in forms.values()}) != len(names):
        return {}
    return forms


def _agrees(text: str, label: str, expected: date) -> bool:
    """Reject a contradictory or incomplete date in a separate milestone list."""
    for marker in re.finditer(rf"\b{label}\s*:\s*", text, re.I):
        value = re.match(_NAMED_DATE, text[marker.end():], re.I)
        if not value or _safe_parse_date(value[0]) != expected:
            return False
    return True


def application_tracks(page: Page, programme: str) -> tuple[ApplicationTrack, ...]:
    """Return the complete set or nothing. Sibling dates are never merged."""
    text = page.text
    if page.stale_if_error or not _TRACK.search(text):
        return ()
    soup = BeautifulSoup(page.html, "html.parser")
    root = soup.select_one("main, [role=main]") or soup.body or soup
    for node in root.select("[hidden], [aria-hidden=true], template, noscript"):
        hidden = clean_space(node.get_text(" "))
        if hidden and hidden in text and any(rx.search(hidden) for rx in (_TRACK, _OPEN, _CLOSE, _ATTENDANCE, _CRITERIA)):
            return ()
    headings = [(h.name, clean_space(h.get_text(" "))) for h in root.find_all(_HEADING)]
    rows = [(i, m[1]) for i, (_, title) in enumerate(headings) if (m := _TRACK.fullmatch(title))]
    names = [name for _, name in rows]
    if not 2 <= len(rows) <= 4 or len(set(map(_words, names))) != len(rows):
        return ()
    level = headings[rows[0][0]][0]
    sections = [title for tag, title in headings[rows[0][0]:] if tag <= level]
    if (len(sections) <= len(rows) or sections[:len(rows)] != [headings[i][1] for i, _ in rows]
            or any(headings[i][0] != level for i, _ in rows)
            or not re.match(r"application (?:procedure|links|process)\b", sections[len(rows)], re.I)):
        return ()
    markers = sections[:len(rows) + 1]
    if any(text.count(marker) != 1 for marker in markers):
        return ()
    offsets = [text.index(marker) for marker in markers]
    if offsets != sorted(offsets):
        return ()
    intro = text[:offsets[0]]
    years = re.findall(r"\b(20\d{2})\s+(?:application )?call\b", text, re.I)
    title = re.sub(r" 20\d{2}$", "", programme.strip())
    if (len(years) != 1 or not re.search(rf"\b{years[0]}\s+(?:application )?call\b", intro, re.I)
            or any(y != years[0] for y in re.findall(r"\b20\d{2}\b", programme))
            or not PROGRAMME_RE.search(title) or not PROGRAMME_RE.sub("", title).strip()
            or PROGRAMME_RE.search(re.sub(re.escape(title), "", intro, flags=re.I))
            or not re.search(rf"\b{re.escape(title)} (?:welcomes|invites) applications\b", intro, re.I)):
        return ()
    year = years[0]
    closings, openings = list(_CLOSE.finditer(intro)), list(_OPEN.finditer(intro))
    if len(closings) != 1 or len(openings) > 1:
        return ()
    deadline = _safe_parse_date(closings[0][1])
    opening = _safe_parse_date(openings[0][1]) if openings else None
    if (not deadline or (openings and (not opening or opening > deadline))
            or not _agrees(text, "deadline", deadline)
            or any(day != deadline for day, _ in _all_deadlines(text))
            or any(_safe_parse_date(m[1]) != deadline for m in _CLOSE.finditer(text))
            or any(_safe_parse_date(m[1]) != opening for m in _OPEN.finditer(text))):
        return ()
    forms = _forms(root, page, names, year)
    if not forms or len(_date_ranges(text)) != len(names) or len(_ATTENDANCE.findall(text)) != len(names):
        return ()
    tracks = []
    for i, name in enumerate(names):
        body = text[offsets[i] + len(markers[i]):offsets[i + 1]].strip()
        attendance = list(_ATTENDANCE.finditer(body))
        ranges = _date_ranges(body)
        claims = _eligibility(body, [n for n in names if n != name])
        if (len(attendance) != 1 or len(ranges) != 1 or not claims or _all_deadlines(body)
                or _OPEN.search(body) or _CLOSE.search(body)):
            return ()
        start, end, quote = ranges[0]
        if (str(start.year) != year or end.year != start.year or not deadline <= start < end
                or not body.startswith(quote, attendance[0].end())
                or not _agrees(text, re.escape(name) + " starts?", start)
                or not _agrees(text, rf"(?:{re.escape(name)}|program(?:me)?) ends?", end)):
            return ()
        tracks.append(ApplicationTrack(
            name=name, heading=markers[i], start_date=start, end_date=end, deadline=deadline,
            deadline_evidence=closings[0][0].strip(),
            duration_evidence=attendance[0][0] + quote, eligibility=_eligibility_text(claims),
            eligibility_evidence=claims,
            application_url=forms[name][0], application_evidence=forms[name][1], instructions=forms[name][2],
            opening_date=opening,
            opening_evidence=openings[0][0] if openings else "",
        ))
    return tuple(tracks)
