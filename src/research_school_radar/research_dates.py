"""Pair a labelled US research calendar with the corresponding student call."""
from __future__ import annotations

from dataclasses import replace
from datetime import date
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from .campus_intake import _RESTRICTION
from .date_extraction import _all_deadlines, _date_ranges, _NAMED_DATE, _safe_parse_date
from .edition_links import _usable
from .models import Page
from .parse import is_excluded_programme
from .research_intake import _EXCLUDED
from .reu_intake import _STOP
from .stipend_terms import REU_BOARD_ALLOWANCE
from .utils import clean_space


_PERIOD = re.compile(
    rf"\b(?:Program Dates Start: ({_NAMED_DATE}) End: ({_NAMED_DATE})|"
    r"(20\d\d) summer program dates: (\d{1,2}/\d{1,2}/20\d\d) [-–] (\d{1,2}/\d{1,2}/20\d\d))\b", re.I,
)
_CUTOFF = re.compile(rf"(?:Application Deadline|Deadline Applications are due by) {_NAMED_DATE}", re.I)
_CONFLICT = re.compile(
    r"\b(?:applications? (?:for (?:summer )?(?:20\d\d )?)?(?:will |are )?open(?:s|ing)?|"
    r"(?:program(?:me)?|internship|research period) (?:will )?(?:starts?|ends?|runs?|begins?)|"
    r"pay (?:their|your) own|at (?:their|your) own expense|alternative period|pending approval|"
    r"(?:expenses|costs) (?:are )?not covered|must (?:pay|cover)|multiple (?:sessions|cohorts))\b", re.I,
)


def _us_date(value: str) -> date | None:
    # Require each day to disambiguate month/day from day/month independently.
    month, day, year = map(int, value.split("/"))
    try:
        return date(year, month, day) if day > 12 else None
    except ValueError:
        return None


def _schedule(text: str) -> dict:
    spans = list(_PERIOD.finditer(text))
    if (len(spans) != 1 or _date_ranges(text) or len(re.findall(r"\bprogram dates\b", text, re.I)) != 1
            or len(re.findall(r"\bdeadline\b", text, re.I)) != 1):
        return {}
    span, = spans
    if span[3]:
        start, end = _us_date(span[4]), _us_date(span[5])
    else:
        start, end = _safe_parse_date(span[1]), _safe_parse_date(span[2])
    if (not start or not end or start.year != end.year or not 21 <= (end - start).days + 1 <= 112
            or (span[3] and int(span[3]) != start.year)):
        return {}
    deadlines = _all_deadlines(text, start)
    if len(deadlines) != 1:
        return {}
    due, evidence = deadlines[0]
    if not _CUTOFF.fullmatch(evidence) or not 0 < (start - due).days <= 365:
        return {}
    return dict(start_date=start, end_date=end, duration_evidence=span[0],
                deadline=due, deadline_evidence=evidence, labelled_period=True)


def _campus(body, text: str, page: Page, fields: dict) -> dict:
    awards = [m for p in body.select("p") if (m := REU_BOARD_ALLOWANCE.fullmatch(clean_space(p.get_text(" "))))]
    if len(awards) != 1:
        return {}
    award, = awards
    tag = re.escape(award["tag"])
    # The programme identifier must agree across the heading, project, award and eligibility.
    title = re.search(rf"\bREU Site: ([\w -]{{5,130}} \({tag}\)) (?:Our )?" + re.escape(fields["duration_evidence"]), text)
    task = re.search(rf"\({tag}\) is a (\d{{1,2}})-week [\w-]+ research program [^.]+?\.", text)
    audience = re.search(r"Eligibility (Applicants must be enrolled [^;]+; Applicants must be U\.S\. citizens "
                         rf"or permanent residents; Applicants must [^;]{{10,160}} the {tag} program [^.]+\.) Deadline", text)
    projects = [match for item in body.select("li") if (match := re.match(
        r"Receive individualized research experiences with [\w -]+ research projects\b",
        clean_space(item.get_text(" ")),
    ))]
    targets = {a["href"] for a in body.select("a[href]")
               if re.search(r"\b(?:apply|application form)\b", clean_space(a.get_text(" ")), re.I)}
    days = (fields["end_date"] - fields["start_date"]).days + 1
    if (not title or not task or not audience or len(projects) != 1 or f"{award['tag']} program faculty mentor" not in text
            or not page.source.name.startswith(f"{award['host']} {award['tag']} ")
            or abs(int(task[1]) * 7 - days) > 2
            or len(targets) != 1 or not re.fullmatch(r"https://etap\.nsf\.gov/award/\d+/opportunity/\d+", next(iter(targets)))
            or re.search(r"[$€£]|\b(?:stipends?|funding|scholarships?|housing|travel|grants?)\b",
                         page.text.replace(award[0], "", 1), re.I)):
        return {}
    return dict(title=title[1], organizer=award["host"], location=award["campus"], eligibility=audience[1],
                application_link=targets.pop(), supervised_project_evidence=projects[0][0],
                mode="in-person", mode_evidence=award[0], funding_available=True,
                funding_type=["stipend", "housing"], funding_scope=award[0], funding_evidence=award[0])


def dated_research_call(page: Page, soup: BeautifulSoup) -> tuple[Page, dict] | None:
    """Only single registered programmes reach here. Keep unlocated calls in review."""
    roots = soup.select("main")
    if (len(roots) != 1 or not _usable(page.url) or not (urlsplit(page.url).hostname or "").endswith(".edu")
            or not _PERIOD.search(page.text) or _STOP.search(page.text)):
        return None
    body, = roots
    text = clean_space(body.get_text(" "))
    scope = text.replace("experts from academia, industry, and the local community.", "experts.")
    if (_EXCLUDED.search(scope) or is_excluded_programme(text) or not (fields := _schedule(text))
            or fields != _schedule(page.text)
            or any(int(y) != fields["start_date"].year for y in re.findall(r"\b20\d\d\b", page.title + " " + page.url))
            or _CONFLICT.search(page.text)):
        return None
    if fields["duration_evidence"].lower().startswith("program dates start:"):
        calendars = [clean_space(ul.get_text(" ")) for ul in body.select("ul, ol")]
        span = fields["duration_evidence"] + " > " + fields["deadline_evidence"]
        task = re.search(r"\bClose interactions between the participants and their [^.]{5,90} mentors "
                         r"provide guidance and feedback throughout the program[^.]*\.", text)
        if (not task or "their research accomplishments" not in text or "their REU outcomes" not in text
                or sum(span in block for block in calendars) != 1 or "REU" not in page.title):
            return None
        # Neither an aggregate value nor room and board establishes a cash amount or venue.
        fields.update(title=page.source.name, supervised_project_evidence=task[0], attendance_unconfirmed=True)
        offers = [match for item in body.select("p") if (match := re.fullmatch(
            r"(Each participant in the [\w -]{3,60} REU Program receives a competitive stipend plus "
            r"full room and board and a travel allowance), a total value of approximately \$[\d,]+\.",
            clean_space(item.get_text(" ")),
        ))]
        if len(offers) == 1 and text.lower().count("stipend") == 1:
            fields.update(funding_evidence=offers[0][1])
        programme = page.title.rpartition(" | ")[-1].removesuffix(" Program")
        host, separator, suffix = page.source.name.rpartition(" " + programme)
        if separator and not suffix and "University" in host and host in page.text:
            fields["organizer"] = host
    else:
        if _RESTRICTION.search(page.text) or not (facts := _campus(body, text, page, fields)):
            return None
        fields.update(facts)
    fields.update(programme_confirmed=True, registered_cohort=True)
    return replace(page, text=text), fields
