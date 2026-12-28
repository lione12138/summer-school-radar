"""Residential research calls with an explicit timeline or compulsory room and board."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from .date_extraction import _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date
from .financial_evidence import RESIDENTIAL_AWARD
from .models import Page
from .programme_scope import research_cohort_evidence
from .utils import clean_space


def _text(node) -> str:
    return clean_space(node.get_text(" ")) if node else ""


def school_submission(soup, text: str, period) -> dict:
    """A school may admit by abstract. Conference talks and post-admission papers are separate."""
    start, end, dates = period
    if (start.year != end.year or _all_deadlines(text) or len(soup.select("h1")) != 1
            or re.search(r"\b(?:online|hybrid|virtual|remote|cancelled|postponed|closed|extended)\b", text, re.I)):
        return {}
    paragraphs = [_text(p) for p in soup.select("p")]
    venues = [m for p in paragraphs if (m := re.fullmatch(
        r"[^.]{0,55}Summer School of the (.{4,100}?) to be held at "
        rf"([A-Z][\w '-]+ University \([A-Z][\w '-]+\)), {re.escape(dates)}", p))]
    applications = [p for p in paragraphs if re.match(r"Please submit an abstract\b", p, re.I)]
    if (len(venues) != 1 or len(applications) != 1 or text.lower().count("submit an abstract") != 1
            or not re.search(r"\bDecisions on acceptance to the summer school\b", text, re.I)):
        return {}
    instruction = re.match(
        r"Please submit an abstract [^.]{1,220}the summer school (?:until|by) "
        r"([A-Za-z]+ \d{1,2}(?:st|nd|rd|th)?, 20\d{2}), to the Organi[sz]ing Committee\b", applications[0],
    )
    cutoff = _safe_parse_date(instruction[1]) if instruction else None
    if not cutoff or not 0 < (start - cutoff).days < 366:
        return {}
    venue = venues[0]
    result = dict(organizer=venue[1], location=venue[2], mode="in-person", mode_evidence=venue[0],
                  deadline=cutoff, deadline_evidence=instruction[0], topic_text=venue[0])
    audiences = [p for p in paragraphs if p.startswith("The summer school addresses ")]
    if len(audiences) == 1:
        result["eligibility"] = audiences[0]
    subtitle = soup.h1.find_next(["h2", "h3"])
    if subtitle and 20 < len(_text(subtitle)) <= 175 and _text(subtitle) in text.partition(venue[0])[0]:
        result["topic_text"] = _text(subtitle)
    terms = [p for p in paragraphs if p.startswith("There are no registration fees associated with the summer school.")]
    if (len(terms) == 1 and re.search(r"\baccommodation .{0,140}for early-career participants will be covered by\b", terms[0])
            and not re.search(r"\b(?:formerly|previously|not|never|cancelled)\b", terms[0], re.I)):
        result.update(funding_evidence=terms[0], funding_scope=terms[0], funding_available=True,
                      funding_type=["accommodation support"])
    return result


def teaching_days(page: Page, soup: BeautifulSoup, text: str) -> dict:
    """Confirm a labelled course window against every numbered day, excluding hotel nights."""
    from datetime import timedelta

    from .date_extraction import _NAMED_DATE, _WEEKDAY, _WEEKDAYS
    from .edition_links import registered_single_page
    from .fee_extraction import _PRICE
    from .urls import safe_external_url

    if (not registered_single_page(page) or _jsonld_events(page.html) or len(soup.select("h1")) != 1
            or re.search(r"\b(?:cancelled|postponed|closed|virtual|online.only|remote|sold out)\b", text, re.I)):
        return {}
    info = re.search(r"\bDate: ([^:]{6,50}) Location: ([^:]{4,65}) Venue: ([^:]{4,80}) "
                     rf"(Deadline\(s\): Application: ({_NAMED_DATE})) Apply now\b", text)
    if not info or info[0] not in page.text or len(periods := _date_ranges(info[1])) != 1:
        return {}
    start, end, span = periods[0]
    cutoff = _safe_parse_date(info[5])
    if not cutoff or not cutoff < start < end or not 4 <= (end - start).days + 1 <= 28:
        return {}
    days = [n for n in soup.select("details > summary") if re.match(r"Day \d", _text(n))]
    if len(days) != (end - start).days + 2 or "Day 0 (Onboarding)" not in _text(days[0]):
        return {}
    onboarding = _text(days[0].parent)
    orientation = re.fullmatch(rf"Day 0 \(Onboarding\) [–—-]?\s*({_WEEKDAY}), ({_NAMED_DATE})",
                               re.sub(r", (?=20\d\d$)", " ", _text(days[0])))
    if (not orientation or not (opening := _safe_parse_date(orientation[2]))
            or _WEEKDAYS[opening.weekday()] != orientation[1].lower()
            or not cutoff < opening <= start or "Course onboarding Online" not in onboarding
            or onboarding not in page.text):
        return {}
    remaining = page.text.replace(onboarding, "", 1)
    for i, day in enumerate(days[1:], 1):
        stamp = re.fullmatch(rf"Day {i} [–—-] ({_WEEKDAY}), ({_NAMED_DATE})", _text(day))
        expected = start + timedelta(days=i - 1)
        if (not stamp or _safe_parse_date(stamp[2]) != expected or _WEEKDAYS[expected.weekday()] != stamp[1].lower()
                or _text(day) not in remaining or "Time Session Location" not in _text(day.parent)
                or re.search(r"\b(?:online|remote|optional attendance)\b", _text(day.parent), re.I)):
            return {}
        remaining = remaining.replace(_text(day), "", 1)
    hotel = re.search(r"\brooms have been reserved for \d+ nights from [^.]{12,95} at the [^.]{1,60} hotel\.", remaining)
    booking = re.search(rf"contact the hotel directly to make a booking [^!?]{{0,120}}?by the deadline of ({_NAMED_DATE})", remaining)
    if not hotel or not booking:
        return {}
    teaching = remaining.replace(hotel[0], "", 1).replace(booking[0], "", 1)
    if _date_ranges(teaching) != periods or _all_deadlines(teaching) != [(cutoff, info[4])]:
        return {}
    heading = _text(soup.h1)
    host = re.search(r"\b([A-Z]{2,12}) Course " + re.escape(heading), text)
    fees = [m for table in soup.select("table") if (m := re.fullmatch(
        rf"Academia ({_PRICE}) PhD Student \1 Industry ({_PRICE})", _text(table)))]
    award = re.search(r"Limited financial assistance is provided by [^.]{2,150} in the form of "
                      r"registration fee waivers ?, travel grants and childcare grants ?\.", text)
    links = [n["href"] for n in soup.select("a[href]") if _text(n) == "Apply now"]
    if (not host or not page.title.startswith(heading) or not info[2].startswith(host[1] + " ")
            or len(fees) != 1 or fees[0][0] not in page.text or not award or award[0] not in page.text
            or re.search(r"\b(?:no financial assistance|(?:assistance|grants|waivers) (?:is |are )?"
                         r"(?:not available|unavailable|withdrawn|discontinued))\b", text, re.I)
            or len(links) != 1 or not safe_external_url(links[0]) or not links[0].startswith("https://")):
        return {}
    return dict(title=heading, organizer=host[1], start_date=start, end_date=end, duration_evidence=span,
                labelled_period=True, deadline=cutoff, deadline_evidence=info[4], location=info[2],
                mode="hybrid", mode_evidence=onboarding, application_link=links[0], fee=fees[0][1],
                fee_evidence=fees[0][0], funding_type=["fee waiver", "travel grant", "childcare grant"],
                funding_available=True, funding_evidence=award[0], funding_scope=award[0])


def residential_call(page: Page, soup: BeautifulSoup, text: str) -> dict:
    """Only use the visible, registered document, with one unambiguous closing date."""
    if (page.url.rstrip("/") != page.source.url.rstrip("/") or _jsonld_events(page.html)
            or re.search(r"\b(?:online.only|virtual|hybrid|remote option|cancelled|postponed|"
                         r"applications? (?:are |now )?closed)\b", page.text, re.I)):
        return {}
    deadlines = _all_deadlines(text)
    if len(deadlines) != 1 or deadlines != _all_deadlines(page.text):
        return {}
    headings = [_text(h) for h in soup.select("h1,h2,h3")]
    if any(h not in page.text for h in headings if h):
        return {}
    if "Program Dates:" in text and research_cohort_evidence(text):
        return _research_timeline(soup, text, headings, deadlines[0])
    return _residential_course(page, soup, text, deadlines[0])


def _research_timeline(soup, text, headings, deadline) -> dict:
    schedules = [h for h in headings if "Program Dates:" in h]
    # The shared parser now recognises the heading itself. Any range
    # elsewhere on the page is still an ambiguous second schedule.
    if len(schedules) != 1 or _date_ranges(text.replace(schedules[0], ".", 1)):
        return {}
    year = re.fullmatch(r"(20\d\d) Program Dates: ([A-Za-z]+ \d{1,2}(?:st|nd|rd|th)? through "
                        r"[A-Za-z]+ \d{1,2}(?:st|nd|rd|th)?)", schedules[0])
    if not year:
        return {}
    period = _date_ranges(f"{year[2]} {year[1]}")
    timelines = [h for h in soup.select("h3") if _text(h) == f"Timeline for {year[1]} REU Applications"]
    if len(period) != 1 or len(timelines) != 1:
        return {}
    table = timelines[0].find_next_sibling()
    if not table or table.name != "table":
        return {}
    rows = []
    for row in table.select("tr"):
        cells = row.find_all(["td", "th"], recursive=False)
        if len(cells) == 2 and re.match(r"Applications (open|close)\b", _text(cells[0])):
            rows.append((_text(cells[0]).split()[1], _safe_parse_date(_text(cells[1])), _text(row)))
    if ([key for key, _, _ in rows] != ["open", "close"]
            or any("NSF ETAP Portal" not in quote for _, _, quote in rows)):
        return {}
    opening, closing = rows[0][1], rows[1][1]
    start, end, _ = period[0]
    if not (opening and closing == deadline[0] and opening < closing < start <= end and start.year == end.year):
        return {}
    links = [a["href"] for a in soup.select("a[href]") if _text(a) == "Apply Through the NSF ETAP Portal"]
    if len(links) != 1 or not re.fullmatch(r"https://etap\.nsf\.gov/award/\d+/opportunity/\d+", links[0]):
        return {}
    titles = [h for h in headings if re.fullmatch(r"REU[-\w ]+ Program for Undergraduates", h)]
    venue = re.search(r"\bThe Setting ([A-Z][\w ]{3,60} Laboratories) \([A-Z]+\) is (University of [A-Z][a-z]+)['’]s "
                      r"[^.]{2,50} field research station\.", text)
    stay = re.search(r"\binterns will participate [^.]{1,140}life in the student dorms\.", text)
    grant = RESIDENTIAL_AWARD.fullmatch(text.partition("Financial Support ")[2].partition(" Eligibility ")[0])
    eligibility = re.search(r"Eligibility (The NSF REU Site grant supports .{50,450}?) The University of ", text)
    summary = re.search(r"Program Description ([^.]{40,240}research projects\.(?: Projects span [^.]{1,200}\.)?)", text)
    if not (len(titles) == 1 and venue and stay and grant and eligibility and summary):
        return {}
    return dict(title=titles[0], organizer=venue[2], location=venue[1], mode="in-person", mode_evidence=stay[0],
                summary=summary[1], eligibility=eligibility[1], topic_text=summary[1], application_link=links[0],
                start_date=start, end_date=end, duration_evidence=schedules[0], labelled_period=True,
                application_opens=opening, opening_evidence=rows[0][2], deadline=closing, deadline_evidence=deadline[1],
                funding_available=True, funding_evidence=grant[0], funding_scope=grant[0],
                funding_type=["stipend", "travel grant", "accommodation support", "meal support"])


def _residential_course(page, soup, text, deadline) -> dict:
    """Count mandatory residential fees even when tuition is waived."""
    titles = [_text(h) for h in soup.select("main h1") if _text(h)]
    if (len(titles) != 1 or not re.fullmatch(r".+ Advanced School of .+ Summer Research Course: .+", titles[0])
            or not page.title.startswith("| ") or "Course Structure" not in text):
        return {}
    dates = _date_ranges(text)
    if len(dates) != 1 or dates != _date_ranges(page.text) or deadline[0] >= dates[0][0]:
        return {}
    source = urlsplit(page.url)
    host = source.hostname or ""
    links = [a["href"] for a in soup.select("a[href]") if _text(a) == "Apply"]
    if (not host.startswith("www.") or not host.endswith(".edu") or not source.path.startswith("/activities/")
            or links != [f"https://herald.{host[4:]}{source.path}/application/new"]):
        return {}
    stay = re.search(r"Students are housed in double-occupancy rooms in ([A-Z]+ student apartments) "
                     r"and provided with [^.]{1,70}\.", text)
    cost = re.search(r"The room and board fee is (\$\d+)\. There are no other fees or tuition\.", text)
    aid = re.search(r"Students who need financial assistance can request it in their course application form[^.]*\.", text)
    overview = re.search(r"Course Structure (The course is \d+ weeks, [^.]{15,220}\.)", text)
    if not (stay and cost and aid and overview):
        return {}
    return dict(programme_confirmed=True, title=titles[0], organizer=page.title[2:], application_link=links[0],
                location=stay[1], mode="in-person", mode_evidence=stay[0], summary=overview[1], topic_text=titles[0],
                fee=cost[1] + " room and board", fee_evidence=cost[0], funding_evidence=aid[0],
                funding_type=["financial aid"], funding_available=True, funding_scope="Need-based financial assistance")
