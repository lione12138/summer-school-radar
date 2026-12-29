"""Keep year-scoped, selectable tracks with unresolved costs or sites in review."""
from __future__ import annotations

from dataclasses import replace
from datetime import date
import re
from urllib.parse import urlsplit

from .date_extraction import _MONTH_NAME, _WEEKDAYS, _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date
from .edition_links import _links, _usable, registered_single_page, visible_programme_html
from .models import Page, ProgrammeSession
from .utils import clean_space


_SPAN = rf"{_MONTH_NAME} \d{{1,2}} [-–] {_MONTH_NAME} \d{{1,2}}"
_PROGRAM = re.compile(rf"((?:Main |Offset )?([1-9]\d?)-week program): ({_SPAN})")
_DUE = re.compile(
    rf"(Student applications(?: & all supporting documents)?|Letters of Recommendation) "
    rf"must be submitted by (?:[1-9]|1[012]):[0-5]\d [ap]m [A-Z]{{2,4}} on "
    rf"([A-Z][a-z]{{2,8}}), ({_MONTH_NAME} \d{{1,2}}, 20\d\d)\."
)
_STOP = re.compile(r"\b(?:cancelled|canceled|postponed|withdrawn|closed|tentative|sold out|extended)\b", re.I)
_PRICE = r"(?:[$€£]|(?:EUR|USD|GBP) )[1-9]\d{0,5}"
_OPTIONS = re.compile(
    rf"\bParticipants may attend for ((?:\d{{1,2}}, ){{0,3}}\d{{1,2}},? or \d{{1,2}}) week sessions "
    rf"\(({_SPAN})\): S ?ession dates: ({_SPAN}(?:, {_SPAN}){{1,4}})\."
)
_CHARGES = re.compile(
    rf" Tuition is ((?:{_PRICE} for \d{{1,2}} weeks?, ){{0,3}}{_PRICE} for \d{{1,2}} weeks?,? or "
    rf"{_PRICE} for \d{{1,2}} weeks?)(?: and includes [^.]{{1,320}})?\."
)


def _text(node) -> str:
    return clean_space(node.get_text(" "))


def _period(span: str, year: str) -> tuple[date, date] | None:
    start, end = (_safe_parse_date(f"{part}, {year}") for part in re.split(" [-–] ", span))
    if start and end and start < end and start.year == end.year == int(year):
        return start, end
    return None


def _single(page: Page, text: str) -> bool:
    return (registered_single_page(page) and _usable(page.url) and not _jsonld_events(page.html)
            and not _date_ranges(page.text) and not _STOP.search(text))


def field_session_options(page: Page, doc, text: str) -> dict:
    """Keep a tuition schedule with the corresponding sessions, never a single inferred price."""
    seasons = [m for h in doc.select("h1,h2,h3")
               if (m := re.match(rf"(20\d\d) Field Season: ({_SPAN})\b", _text(h)))]
    options = _OPTIONS.search(text)
    deadlines = _all_deadlines(page.text)
    if (len(seasons) != 1 or not options or not _single(page, text) or len(deadlines) != 1
            or text.count("Participants may attend for") != 1 or text.count("Field Season:") != 1
            or not (charges := _CHARGES.match(text, options.end()))):
        return {}
    season, = seasons
    year, span = season.groups()
    cutoff, proof = deadlines[0]
    if (span != options[2] or not (window := _period(span, year)) or cutoff >= window[0]
            or str(cutoff.year) != year or not proof.lower().startswith("deadline for applications is ")
            or any(y != year for y in re.findall(r"\b20\d\d\b", page.title + " " + page.url))
            or any(s not in page.text for s in (season[0], options[0], charges[0].strip(), proof))):
        return {}
    weeks = re.findall(r"\d+", options[1])
    spans = options[3].split(", ")
    costs = re.findall(rf"({_PRICE}) for (\d+) weeks?", charges[1])
    if (len(set(weeks)) != len(weeks) or len(spans) != len(weeks) or len(set(spans)) != len(spans)
            or len(re.findall(_SPAN, text)) != len(weeks) + 2
            or re.findall(_PRICE, text) != [price for price, _ in costs]
            or len(costs) != len(weeks) or {w for _, w in costs} != set(weeks)):
        return {}
    prices = {w: price for price, w in costs}
    sessions = []
    for width, period in zip(weeks, spans):
        pair = _period(period, year)
        if not pair or not window[0] <= pair[0] < pair[1] <= window[1]:
            return {}
        session = ProgrammeSession(f"{width} weeks · {prices[width]}", *pair)
        if abs(session.duration_days - int(width) * 7) > 1:
            return {}
        sessions.append(session)
    if min(s.start_date for s in sessions) != window[0] or max(s.end_date for s in sessions) != window[1]:
        return {}
    host = page.title.partition(" - ")[0]
    teaching = re.search(r"\bField school students will receive instruction in [^.]{10,400}\.", text)
    venue = re.search(r"\bThe " + re.escape(host) +
                      r" is seeking qualified applicants for its next season of fieldwork at the site of ([^.]{3,130})\.", text)
    links = {u for u, name in _links(page, soup=doc) if name == "application" and urlsplit(u).path != "/"}
    if (not teaching or not venue or len(links) != 1 or page.url in links or page.source.name != host + " Field School"
            or teaching[0] not in page.text or venue[0] not in page.text):
        return {}
    return dict(
        title=page.source.name, organizer=host, sessions=sessions, summary=teaching[0], application_link=links.pop(),
        duration_evidence=options[0], deadline=cutoff, deadline_evidence=proof,
        location=venue[1], mode="in-person", mode_evidence=venue[0],
        fee=charges[1], fee_eur=None, fee_evidence=charges[0].strip(),
        funding_available=None, funding_type=[], funding_evidence="", funding_scope="",
        source_conflicts=["Session-specific tuition cannot be represented by one verified participant fee."],
    )


def fellowship_sessions(page: Page) -> tuple[Page, dict] | None:
    """A fellowship's separate vacancy links need site-level verification before publication."""
    doc = visible_programme_html(page)
    text = _text(doc)
    headings = [h for h in doc.select("h2,h3") if _text(h).endswith(" Program Dates")]
    if (len(headings) != 1 or not _single(page, text) or len(doc.select("h1")) != 1
            or _all_deadlines(page.text) or _text(doc.h1) not in page.title):
        return None
    heading, = headings
    label = re.fullmatch(r"(20\d\d) ([A-Z]{2,12}) Program Dates", _text(heading))
    schedule = heading.find_next_sibling()
    if not label or not schedule or schedule.name not in {"ul", "ol"}:
        return None
    year, acronym = label.groups()
    title = _text(doc.h1)
    notice = f"{year} {acronym} Vacancy Announcements are open!"
    if (not title.endswith(f"Summer Undergraduate Research Fellowship ({acronym})")
            or text.count(notice) != 1 or text.index(notice) > text.index(label[0])
            or text.count("must be submitted by") != 2 or text.count("Due dates:") != 1
            or any(y != year for y in re.findall(r"\b20\d\d\b", page.title + " " + page.url))):
        return None
    due = {}
    for li in doc.select("li"):
        if not (proof := _DUE.fullmatch(_text(li))):
            continue
        role = proof[1].split()[0]
        day = _safe_parse_date(proof[3])
        if (not day or str(day.year) != year or not _WEEKDAYS[day.weekday()].startswith(proof[2].lower())
                or role in due):
            return None
        due[role] = day, proof[0]
    if set(due) != {"Student", "Letters"} or f"Due dates: {due['Student'][1]} {due['Letters'][1]} {label[0]}" not in text:
        return None
    cutoff, proof = due["Student"]
    tracks = []
    for li in schedule.find_all("li", recursive=False):
        row = _PROGRAM.fullmatch(_text(li))
        if not row or not (pair := _period(row[3], year)):
            return None
        start, end = pair
        # Count calendar weeks touched, allowing a midweek orientation.
        if (not cutoff <= due["Letters"][0] < start or start.weekday() >= 5 or end.weekday() >= 5
                or abs((end - start).days + 1 - 7 * int(row[2])) > 4
                or ((end - start).days + start.weekday()) // 7 + 1 != int(row[2])):
            return None
        tracks.append(ProgrammeSession(row[1], start, end))
    dates = f"{label[0]} {_text(schedule)}"
    task = re.search(r"\bSpend your summer .{1,55}?weeks of hands-on lab experience with [^.]{1,85}mentors "
                     r"in one of [^.]{3,100}\.", text)
    audience = re.search(r"\bEligibility and Requirements (You must be .{30,850}?) How to Apply\b", text)
    if (not task or not audience or "undergraduate student" not in audience[1] or dates not in text
            or len(re.findall(_SPAN, text)) != len(tracks)
            or any(quote not in page.text for quote in (title, task[0], audience[1], proof, dates))
            or len(tracks) < 2 or len({s.name for s in tracks}) != len(tracks)
            or len({(s.start_date, s.end_date) for s in tracks}) != len(tracks)
            or text.count("-week program:") != len(tracks)
            or len({a["href"] for a in doc.select("a[href]") if _text(a).startswith(acronym + " ")
                    and _usable(a["href"]) and a.find_previous("h2") and _text(a.find_previous("h2")) == notice}) < 2):
        return None
    # Retain the common application page only. A previous cohort's stipend
    # and a site-specific housing offer cannot be applied to every track.
    return replace(page, text=text), dict(
        title=title, registered_cohort=True, programme_confirmed=True, sessions=tracks,
        start_date=min(s.start_date for s in tracks), end_date=max(s.end_date for s in tracks),
        duration_evidence=dates, deadline=cutoff, deadline_evidence=proof, eligibility=audience[1],
        supervised_project_evidence=task[0], summary=task[0], attendance_unconfirmed=True,
        fee="", fee_eur=None, funding_available=None, funding_type=[], funding_evidence="", funding_scope="",
        source_conflicts=["Separate site applications require individual attendance and funding checks."],
    )
