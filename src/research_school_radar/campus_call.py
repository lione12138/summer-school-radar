"""Single-edition schools with an on-page registration form and a restricted fee waiver."""
from __future__ import annotations

import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from .date_extraction import _MONTH_NAME, _all_deadlines, _date_ranges, _jsonld_events
from .financial_evidence import STUDENT_EXEMPTION
from .models import Page
from .urls import safe_external_url
from .utils import clean_space


def _text(node: Tag) -> str:
    return clean_space(node.get_text(" "))


def _section(main: Tag, name: str) -> Tag | None:
    labels = [h for h in main.select("h2,h3,h4") if _text(h).rstrip(":").casefold() == name]
    return labels[0].find_next_sibling() if len(labels) == 1 else None


def campus_call(page: Page, soup: BeautifulSoup) -> dict:
    """Resolve a registration cutoff only within the current school's own application."""
    if (page.url != page.source.url or not soup.main or len(soup.select("main form")) != 1
            or page.stale_if_error or not page.source.programme_key or page.source.layer not in {"1", "1.5"}):
        return {}
    main = soup.main
    registration = _section(main, "registration")
    venue = _section(main, "location")
    if not registration or not venue or not registration.form:
        return {}
    form = registration.form
    try:
        action = urljoin(page.url, str(form.get("action", "")))
    except ValueError:
        return {}
    if (not safe_external_url(action) or urlsplit(action).netloc != urlsplit(page.url).netloc
            or not form.select_one('input[type="file"]:not([disabled])')
            or not form.select_one('[type="submit"]:not([disabled])')):
        return {}

    # Read the call before the form controls. Some hosts punctuate the date
    # "February, 12, 2027". Normalize only this label and retain the raw quote.
    form_text = _text(form)
    if not form_text:
        return {}
    intro = _text(registration).partition(form_text)[0].strip()
    call = re.fullmatch(r"(Registration is open until [^.]{6,35}\.) (.+)", intro, re.I)
    if not call or not STUDENT_EXEMPTION.fullmatch(call[2]) or intro not in page.text:
        return {}
    text = _text(main)
    periods = _date_ranges(page.text)
    titles = [_text(h) for h in main.select("h1,h2")
              if re.search(r"\b(?:spring|summer|winter|autumn|fall) school\b", _text(h), re.I)]
    if (len(periods) != 1 or len(titles) != 1 or not page.title.startswith(titles[0])
            or not re.fullmatch(r"[\w ’'.-]{4,85} Campus, [\w -]{2,40}", _text(venue))
            or _jsonld_events(page.html) or _text(venue) not in page.text
            or re.search(r"\b(?:cancelled|postponed|closed|no longer|online|hybrid|virtual|fees?|tuition|costs?|"
                         r"scholarships?|deadline|session [ab12])\b|[$€£]|\b(?:USD|EUR|GBP)\b", text, re.I)):
        return {}
    start, end, schedule = periods[0]
    normalized = re.sub(rf"({_MONTH_NAME}), (?=\d)", r"\1 ", call[1], flags=re.I)
    dates = _all_deadlines(text.replace(call[1], normalized), event_start=start)
    if (start.year != end.year or schedule not in text or re.findall(r"\b20\d\d\b", titles[0]) != [str(start.year)]
            or len(dates) != 1 or dates[0][0] > start or dates[0][1] not in normalized):
        return {}
    result = dict(title=titles[0], deadline=dates[0][0], deadline_evidence=call[1],
                  location=_text(venue), mode="in-person", mode_evidence=_text(venue),
                  fee=call[2], fee_evidence=call[2], fee_eur=None)
    if organizers := _section(main, "organizers"):
        credit = re.fullmatch(r"This [\w -]{3,40} is organi[sz]ed by (?:the )?([^.]{4,180})\.?", _text(organizers))
        if credit and credit[1] in page.text:
            result["organizer"] = credit[1]
    audience = re.search(r"\bAre you an? (?:Master|PhD|graduate)\b.{10,460}?This school is [^.]{5,220}\.", text, re.I)
    if audience and audience[0] in page.text:
        result["eligibility"] = audience[0]
    lessons = re.search(r"\b(?:Lectures|Workshops|Practical sessions): ([^.]{20,260}\. [^.]{20,260}\."
                        r"(?: The detailed program(?:me)? will be announced shortly\.)?)", text)
    if lessons and lessons[1] in page.text:
        result["summary"] = lessons[1]
    # A registration form can offer unrelated disciplines in a selection list.
    result["topic_text"] = text.partition(call[1])[0]
    return result
