"""Dated student fellowships with a separate application window and supervised lab placement."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from .date_extraction import _NAMED_DATE, _date_ranges, _jsonld_events, _safe_parse_date
from .edition_links import visible_programme_html
from .models import Page
from .stipend_terms import LIVING
from .urls import safe_external_url
from .utils import clean_space


def _text(node) -> str:
    return clean_space(node.get_text(" "))


def _sections(main) -> dict[str, str]:
    """Mobile and desktop accordions can repeat the same terms. Never choose between mismatches."""
    sections = {}
    for heading in main.select("button,h2,h3,h4"):
        label = _text(heading)
        if label not in {"Eligibility", "Program Dates and Times", "Program Components", "Stipend Award"}:
            continue
        body = heading.find_next_sibling()
        if not body or not (quote := _text(body)) or sections.setdefault(label, quote) != quote:
            return {}
    return sections


def _calendar(text: str, timing: str, schedule: str) -> dict:
    periods = _date_ranges(schedule)
    window = re.search(rf"\bApplications are open ({_NAMED_DATE}) through ({_NAMED_DATE})\.", text)
    commitment = re.search(r"You are expected to commit 40 hours/week over the (\d{1,2})-week program period\.", timing)
    if not window or not commitment or len(periods) != 1 or _date_ranges(text) != periods:
        return {}
    start, end, span = periods[0]
    opening, cutoff = _safe_parse_date(window[1]), _safe_parse_date(window[2])
    # The placement dates must also appear in the separate full-time commitment.
    stated = _date_ranges(timing)
    if (not opening or not cutoff or not opening < cutoff < start < end or start.year != end.year
            or not 3 <= int(commitment[1]) <= 16 or not 0 <= 7 * int(commitment[1]) - (end - start).days - 1 <= 2
            or len(stated) != 1 or stated[0][:2] != (start, end) or schedule != f"Program Dates: {span}"
            or len(re.findall(r"\bApplications? (?:are |is |will )?(?:now )?(?:open|close)", text, re.I)) != 1
            or any(_safe_parse_date(stamp) not in {start, end, opening, cutoff}
                   for stamp in re.findall(_NAMED_DATE, text))
            or re.search(r"\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b|\b20\d\d-\d\d-\d\d\b", text)):
        return {}
    return dict(deadline=cutoff, deadline_evidence=window[0], application_opens=opening,
                opening_evidence=window[0], start_date=start, end_date=end,
                duration_evidence=span, labelled_period=True)


def registered_fellowship(page: Page, soup: BeautifulSoup) -> dict:
    if (page.stale_if_error or not page.source.programme_key or page.source.layer != "1"
            or page.url != page.source.url or _jsonld_events(page.html) or len(soup.select("h1")) != 1):
        return {}
    title = _text(soup.h1)
    host = page.title.removeprefix(title + " | ")
    if (host == page.title or not title.endswith("Student Research Fellowship") or host not in page.text
            or not (institution := re.fullmatch(r"([A-Z]{2,10}) ([\w -]{3,80} (?:Center|Institute))", host))):
        return {}
    # Programme tabs sometimes sit inside a navigation element. Read only
    # visible, labelled content within main. The application card must be outside navigation.
    main = visible_programme_html(page, keep_navigation=True).main
    if not main or len(soup.select("main")) != 1:
        return {}
    text = _text(main)
    check = re.sub(r"online application|donation online|may not have previous research experience", "", text, flags=re.I)
    if re.search(r"\b(?:closed|withdrawn|cancell?ed|postponed|tentative|no longer|not accepting|"
                 r"deadline|extended|online|remote(?:ly)?|hybrid|virtual|optional|flexible dates|"
                 r"tuition|fees?|costs?|USD|unpaid|subject to|not|no|provisional|limited|unavailable|"
                 r"if funds permit|pending approval|previous year|prior editions?|session [ab12])\b", check, re.I):
        return {}
    forms = [a for a in soup.main.select("a[href]") if _text(a).lower() == "apply now"]
    if len(forms) != 1 or not (card := forms[0].find_parent("div")):
        return {}
    portal = urlsplit(safe_external_url(forms[0]["href"]))
    if (portal.scheme != "https" or portal.username is not None or portal.query or portal.fragment or portal.port
            or not (portal.hostname or "").endswith("." + institution[1].lower() + ".edu")):
        return {}
    lines = [_text(n) for n in card.select("li")]
    if len(lines) != 2 or not (venue := re.fullmatch(r"Location: ([A-Z][\w' -]{1,36}, [A-Z]{2})", lines[1])):
        return {}
    parts = _sections(main)
    timing = parts.get("Program Dates and Times", "")
    calendar = _calendar(text, timing, lines[0])
    intro = re.search(r"The " + re.escape(title) + r" engages " + institution[1]
                      + r" medical students in [^.]{6,72} research during the summer [^.]{6,86}\.", text)
    audience = re.match(r"You are encouraged to apply if you: Have completed [^.]{4,120} "
                        + institution[1] + r" School of Medicine\. [^.]{4,100}\. "
                        r"Have identified a primary mentor and laboratory in which to conduct research\.",
                        parts.get("Eligibility", ""))
    placement = re.match(r"Fellows will be paired with a faculty researcher at ([\w -]{2,48}), [^.]{5,100}\.",
                         parts.get("Program Components", ""))
    award = re.fullmatch(r"(" + LIVING.pattern + ")"
                         r"(?: and \$[1-9][\d,]* to support travel to a national scientific conference)?\."
                         r"(?: The stipend will be paid in installments throughout the program\.)?",
                         parts.get("Stipend Award", ""))
    if (not calendar or not intro or not audience or not placement or placement[1] not in institution[2]
            or any(int(year) != calendar["start_date"].year for year in re.findall(r"\b20\d\d\b", title))
            or not any(_text(p) == calendar["deadline_evidence"] for p in soup.main.select("p,li"))
            or not award or award[2] not in title or not timing.startswith(f"The {award[2]} Fellowship will take place ")
            or "Stipend Award " + award[0] not in text
            or re.search(r"[$€£]|\bstipends?\b", text.replace("Stipend Award " + award[0], ""), re.I)
            or any(v not in page.text for v in [*parts.values(), intro[0], lines[1], calendar["deadline_evidence"],
                                               calendar["duration_evidence"]])):
        return {}
    # Conference travel is separate from reaching the placement. Only the
    # living stipend belongs to the benefit filters. Keep both amounts in the overview.
    return dict(calendar, title=title, organizer=host, mode="in-person", mode_evidence=lines[1],
                location=venue[1], eligibility=audience[0], programme_confirmed=True, registered_cohort=True,
                application_link=portal.geturl(), summary=f"{intro[0]} {placement[0]} {award[0]}",
                topic_text=f"{intro[0]} {audience[0]}",
                funding_available=True, funding_type=["stipend"], funding_evidence=award[1], funding_scope="")
