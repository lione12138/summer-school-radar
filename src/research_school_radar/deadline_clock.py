"""Keep a complete, visible application time beside an already selected deadline."""
from __future__ import annotations

import re
from datetime import date

from .edition_links import registered_single_page, visible_programme_html
from .models import Page
from .utils import clean_space

_MONTHS = "January February March April May June July August September October November December".split()
_WEEKDAYS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()
_CLOCK = r"(?P<clock>noon|(?:[01]?\d|2[0-3]):[0-5]\d|(?:[01]\d|2[0-3])[0-5]\dhrs|(?:0?[1-9]|1[0-2])(?::[0-5]\d)? ?[ap]\.?m\.?)"
_RECEIPT = "All applications and the Letter of Good Standing submission must be complete and received by the "


def _day_pattern(day: date, *, year: bool = True) -> str:
    month = _MONTHS[day.month - 1]
    name = rf"(?:{month}|{month[:3]}\.?)"
    number = f"{day.day:02d}" if day.day >= 10 else f"0?{day.day}"
    suffix = "th" if 11 <= day.day <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(day.day % 10, "th")
    number += rf"(?:{suffix})?"
    weekday = _WEEKDAYS[day.weekday()]
    stamp = rf"(?:{weekday},? )?(?:{number} {name}|{name} {number})"
    return rf"{stamp},? {day.year}" if year else stamp


def _period_pattern(opened: date, day: date) -> str:
    return rf"Application period: (?:[1-9]|1[0-2]) [ap]m on {_day_pattern(opened)}, to {_CLOCK} on {_day_pattern(day)}"


def _competing_clock(context: str, stamp: str) -> bool:
    # A correction can omit the date, or put it after the time and zone.
    # Ignore unrelated clocks such as the host's contact-centre hours.
    for other in re.finditer(rf"\b{_CLOCK}\b", context, re.I):
        nearby = context[max(0, other.start() - 72):other.end() + 56]
        if re.search(rf"\b(?:{stamp}|deadline|extend(?:ed)?|extension|revised|updated|applications? (?:are )?due)\b",
                     nearby, re.I):
            return True
    return False


def timed_deadline_evidence(page: Page, day: date, prior: str, opened: date | None) -> str:
    """Only extend an unambiguous date on the original registered page, before audit."""
    if not prior or not registered_single_page(page) or page.text.count(prior) != 1:
        return prior
    stamp = _day_pattern(day)
    repeated_endpoints = []
    if re.fullmatch(rf"application deadline:? {stamp}", prior, re.I):
        pattern = rf"{re.escape(prior)} (?:at )?{_CLOCK} (?:ET|EST|EDT|CST|CDT)\b"
        if prior + " (" in page.text:
            pattern = rf"{re.escape(prior)} \({_CLOCK}, U\.S\. Pacific Standard Time\)"
    elif re.fullmatch(rf"application will close on {stamp}", prior, re.I):
        # An explicit all-applicant receipt rule on the same day may be
        # more precise than the reminder. Never use a separate letter deadline.
        pattern = rf"{_RECEIPT}application deadline, which is {stamp} at {_CLOCK} (?:EST|EDT)\b"
    elif opened and opened < day and re.fullmatch(_period_pattern(opened, day), prior, re.I):
        # A key-dates table can repeat both endpoints of the quoted period.
        repeated_endpoints = re.split(", to ", prior.split(": ", 1)[1], flags=re.I)
        pattern = rf"{re.escape(prior)} \(JST\)"
    else:
        return prior
    matches = list(re.finditer(rf"\b{pattern}\.?", page.text, re.I | re.ASCII))
    if len(matches) != 1:
        return prior
    match = matches[0]
    before, after = page.text[:match.start()], page.text[match.end():]
    if (re.search(r"\b(?:priority|early|late|funding|grant|scholarship|visa|housing|financial aid|faculty|"
                  r"recommendation|abstract|poster|international|domestic|travel|support)\b"
                  r"(?:[ -](?:bird|students?|applicants?|candidates?|residents?|round|only)){0,2}"
                  r"[\s:;/|–—-]+$", before[-72:], re.I)
            or re.match(r"\s*(?:[/,():;|–—-]|(?:for|or|except|only|if|unless|and|to|through|but)\b)", after, re.I)):
        return prior
    for context in (before, after):
        for endpoint in repeated_endpoints:
            context = re.sub(rf"\b{re.escape(endpoint)}\b(?! (?!\(?(?:JST|Japan Standard Time)\b)(?:\(|[A-Z]{{2,5}}\b))",
                             " ", context)
        if _competing_clock(context, stamp):
            return prior
    visible = clean_space(visible_programme_html(page).get_text(" ", strip=True))
    return match[0] if match[0] in visible and prior in visible else prior
