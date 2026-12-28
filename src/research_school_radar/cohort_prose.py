"""Recover a single registered undergraduate cohort with a narrative, twice-stated schedule."""
from __future__ import annotations

from datetime import date
import re
from urllib.parse import urlsplit

from .cohort_recall import _CONFLICT
from .date_extraction import (
    _MONTH_NAME, _NAMED_DATE, _WEEKDAY, _WEEKDAYS, _all_deadlines, _date_ranges,
    _jsonld_events, _safe_parse_date,
)
from .edition_links import visible_programme_html
from .financial_evidence import dated_stipend
from .models import Page
from .urls import safe_external_url
from .utils import clean_space


def _period(text: str, code: str) -> dict:
    """Bind the application and both endpoints to the same explicitly named edition."""
    schedule = re.search(
        rf"\b{code} (['’]\d{{2}}|20\d{{2}}) is scheduled to begin ({_WEEKDAY}), ({_NAMED_DATE}) "
        rf"and conclude ({_WEEKDAY}), ({_NAMED_DATE})\.", text,
    )
    if not schedule or text.count("is scheduled to begin") != 1:
        return {}
    start, end = _safe_parse_date(schedule[3]), _safe_parse_date(schedule[5])
    if (not start or not end or not 21 <= (end - start).days <= 112 or start.year != end.year
            or schedule[2].lower() != _WEEKDAYS[start.weekday()] or schedule[4].lower() != _WEEKDAYS[end.weekday()]):
        return {}
    year = start.year
    edition = rf"(?:['’]{year % 100:02d}|{year})"
    call = re.search(
        rf"\bThe application for {code} {edition} is now open and the deadline is ({_NAMED_DATE})\.", text,
    )
    editions = re.findall(rf"\b{code} (['’]\d{{2}}|20\d{{2}})\b", text)
    if (not call or text.casefold().count("the application for ") != 1
            or any(not re.fullmatch(edition, tag) for tag in editions)):
        return {}
    cutoff = _safe_parse_date(call[1])
    if not cutoff or cutoff >= start or {d for d, _ in _all_deadlines(text, start)} != {cutoff}:
        return {}
    # Check the separately stated attendance window, including its own year.
    attendance = re.findall(
        rf"\bFor the (20\d{{2}}) program(?:me)?, participants are scheduled to attend from "
        rf"({_MONTH_NAME} \d{{1,2}}) through ({_MONTH_NAME} \d{{1,2}})\b", text,
    )
    if len(attendance) != 1:
        return {}
    cohort, first, last = attendance[0]
    # No other yearless deadlines, alternate dates or numeric calendars.
    short_dates = re.findall(rf"\b{_MONTH_NAME} \d{{1,2}}\b", re.sub(_NAMED_DATE, "", text))
    if (short_dates != [first, last] or _safe_parse_date(f"{first}, {cohort}") != start
            or _safe_parse_date(f"{last}, {cohort}") != end
            or any(_safe_parse_date(d) not in {cutoff, start, end} for d in re.findall(_NAMED_DATE, text))
            or re.search(r"\b(?:20\d\d-\d\d-\d\d|\d{1,2}[./-]\d{1,2}[./-]\d{2,4})\b", text)):
        return {}
    return dict(start_date=start, end_date=end, duration_evidence=schedule[0], labelled_period=True,
                deadline=cutoff, deadline_evidence=call[0])


def _award(text: str, code: str, start: date) -> dict:
    """A fixed stipend is separate from conditional lodging and travel exclusions."""
    award = dated_stipend(text, start.year)
    if (not award or award["code"] != code or text.casefold().count("the stipend for ") != 1
            or {m.removesuffix(".00") for m in re.findall(r"\$[\d,]*\d(?:\.\d+)?", text)} != {award["amount"]}
            or re.search(r"\b(?:fees?|tuition|limited (?:funding|stipends?)|no (?:funding|stipends?)|"
                         r"stipends? (?:may|might|depend|vary|only)|competitive stipends?|only|subject to|"
                         r"(?:travel|meals?) (?:expenses )?(?:is |are |will be )(?:reimbursed|covered|provided))\b",
                         text, re.I)):
        return {}
    limits = re.search(
        r"\bParticipants living outside [^.]{1,80} are provided with housing at no additional cost[^.]{0,90}\. "
        r"Participants are not provided with reimbursement for travel[^.]{0,80}\.", text,
    )
    if not limits and re.search(r"\b(?:travel|housing|meals?)\b", text, re.I):
        return {}
    return dict(funding_available=True, funding_type=["stipend"], funding_evidence=award[0],
                funding_scope=limits[0] if limits else "")


def prose_cohort(page: Page) -> dict:
    if ("is scheduled to begin" not in page.text or not page.source.programme_key or page.stale_if_error
            or page.source.layer != "1" or page.url != page.source.url or not page.html
            or _date_ranges(page.text) or _jsonld_events(page.html)):
        return {}
    soup = visible_programme_html(page)
    if len(soup.select("main")) != 1 or len(soup.select("h1")) != 1 or not soup.main.h1:
        return {}
    text = clean_space(soup.main.get_text(" "))
    title = re.fullmatch(
        r"Summer Program(?:me)? for Undergraduate Research \(([A-Z][A-Z0-9]{1,10})\) at (?:the )?([A-Z][\w &'’-]{3,90})",
        clean_space(soup.main.h1.get_text(" ")),
    )
    # Only the paperwork may be online. Never reinterpret a remote or mixed cohort.
    check = re.sub(r"\bonline (?=(?:application|form|(?:recommendation )?questionnaire)s?\b)", "", text, flags=re.I)
    if (not title or not re.search(r"\b(?:University|College|Institute)\b", title[2])
            or _CONFLICT.search(check) or re.search(r"\b(?:optional|provisional|not (?:yet )?open|"
                                                    r"international students are not eligible)\b", check, re.I)):
        return {}
    host = (urlsplit(safe_external_url(page.url)).hostname or "").removeprefix("www.")
    links = {urlsplit(safe_external_url(a["href"])) for a in soup.main.select("a[href]")
             if clean_space(a.get_text(" ")).casefold() == "apply now"}
    if not host or len(links) != 1:
        return {}
    link = links.pop()
    if (link.scheme != "https" or link.username is not None or not link.path.strip("/")
            or not ("." + (link.hostname or "")).endswith("." + host)):
        return {}
    code = title[1]
    period = _period(text, code)
    if not period or not (support := _award(text, code, period["start_date"])):
        return {}
    campus = re.search(
        rf"\b{code} takes place at (?:the )?{re.escape(title[2])} in ([A-Z][\w'-]*(?: [A-Z][\w'-]*){{0,2}}, "
        r"[A-Z][\w'-]*(?: [A-Z][\w'-]*){0,2}) ?\.", text,
    )
    work = re.search(rf"\b{code} participants (?:may|will) explore research [^?!]{{1,360}}?"
                     r"Faculty members review applications and select the students they wish to host\.", text)
    criteria = re.search(rf"\b{code} is intended for undergraduate students currently enrolled [^.?!]{{1,180}}\.", text)
    if (not campus or text.count("takes place at") != 1 or not work or not criteria
            or not re.search(r"\bParticipants must (?:be able to )?provide a full-time effort"
                             r"(?: \(\d{1,2} hours/week\))? and be present for the full duration\b", text)):
        return {}
    visa = re.search(r"\bInternational students studying [^.?!]{1,100} on an? ([A-Z]-\d) visa "
                     r"are eligible to apply[^.?!]{0,60}\. The \1 status is required for participation\.", text)
    if not visa and re.search(r"\b(?:international students|visa)\b", text, re.I):
        return {}
    result = dict(period, **support, programme_confirmed=True, registered_cohort=True, title=title[0],
                  organizer=title[2], location=campus[1], mode="in-person", mode_evidence=campus[0],
                  summary=work[0], topic_text=work[0], eligibility=criteria[0])
    if (any(v not in page.text for v in result.values() if isinstance(v, str) and v != "in-person")
            or (visa and visa[0] not in page.text)):
        return {}
    if visa:
        result["eligibility"] += " … " + visa[0]
    return result
