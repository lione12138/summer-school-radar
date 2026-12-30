"""Admission windows and participant evidence for individual residential school notices."""
from __future__ import annotations

from datetime import date
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from .date_extraction import (
    _all_deadlines, _date_ranges, _NAMED_DATE, _safe_parse_date, _WEEKDAY, _WEEKDAYS, application_opening,
)
from .edition_links import _usable, registered_single_page
from .financial_evidence import CAPPED_TRAVEL, PARTICIPANT_FARE, PARTICIPANT_PRICE, RESIDENTIAL_PRICE
from .models import Page
from .utils import clean_space


AMBIGUOUS_SCHEDULE = re.compile(
    r"\b(?:one week|either week|single week|per week|week [12] only|choose|optional|separately|"
    r"alternative dates|part[- ]time|tracks|track [a-z0-9]|cohorts?|session [12]|online|virtual|hybrid|remote|"
    r"cancelled|canceled|postponed|registration closed|fully booked|waiting list|sold out|"
    r"grants? (?:cancelled|unavailable|exhausted)|no (?:accommodation )?grants?|not available|"
    r"free registration|only (?:week|the first|the second)|(?:first|second) (?:week|call|round) only|"
    r"(?:attend|select|register for|apply to|registration for) (?:only )?(?:week [12]|the (?:first|second) week)|"
    r"applications? (?:are |have )?(?:closed|not open)|venue (?:TBC|to be confirmed))\b", re.I,
)


def school_admissions(page: Page, text: str, start: date) -> dict:
    calls = list(re.finditer(rf"\bApplications? deadline: ({_NAMED_DATE})", text, re.I))
    cutoff = _safe_parse_date(calls[0][1]) if len(calls) == 1 else None
    deadlines = _all_deadlines(text, start)
    result = {}
    if not calls:
        if len(deadlines) != 1:
            return {}
        cutoff, proof = deadlines[0]
    else:
        if not cutoff:
            return {}
        proof = calls[0][0]
        if any(d != cutoff for d, _ in deadlines):
            # Applicants and admitted participants use different forms.
            timeline = re.search(
                rf"\b(Application opens: ({_NAMED_DATE})) {re.escape(proof)} "
                rf"Notification of acceptance: by ({_NAMED_DATE}) Registration opens: ({_NAMED_DATE}) "
                rf"Registration deadline: ({_NAMED_DATE})", text, re.I,
            )
            if (not timeline or timeline[0] not in page.text
                    or len(re.findall(r"\bApplications? opens?:", text, re.I)) != 1):
                return {}
            opens, decision, register, pay = map(_safe_parse_date, timeline.groups()[1:])
            if (not all((opens, decision, register, pay)) or not opens < cutoff < decision <= register <= pay < start
                    or {d for d, _ in deadlines} != {cutoff, pay}):
                return {}
            result.update(application_opens=opens, opening_evidence=timeline[1])
    if cutoff >= start or proof not in page.text:
        return {}
    return dict(result, deadline=cutoff, deadline_evidence=proof)


_PREPARATION = re.compile(r"\bonline (?:preparatory|orientation|preparation) session\b", re.I)
_WINDOW = re.compile(rf"Applications open (?:on )?{_NAMED_DATE} and close (?:on )?({_NAMED_DATE})\.", re.I)


def _school_window(page: Page, text: str, paragraphs: list[str], start: date) -> dict:
    windows = [m for p in paragraphs if (m := _WINDOW.match(p))]
    if not windows:
        return school_admissions(page, text, start)
    if len(windows) != 1 or windows[0][0] not in page.text:
        return {}
    window = windows[0]
    due = _safe_parse_date(window[1])
    opening = application_opening(page.text, due)
    if (not due or not opening or not opening[0] < due < start or opening[1] not in window[0]
            or any(day != due for day, _ in _all_deadlines(page.text, start))
            or re.search(r"\b(?:deadline|apply by|applications? close|and close on|priority|early bird)\b",
                         page.text.replace(window[0], "", 1), re.I)):
        return {}
    return dict(application_opens=opening[0], opening_evidence=opening[1], deadline=due, deadline_evidence=window[0])


def _school_costs(text: str, paragraphs: list[str]) -> dict:
    """The award ceiling is not the fee. Retain the whole cost and eligibility paragraphs."""
    prices = [m for p in paragraphs if (m := PARTICIPANT_PRICE.match(p))]
    if len(prices) != 1:
        return {}
    price = prices[0]
    if (price.string not in text
            or re.search(r"\b(?:per|only|additional|extra|provisional|plus|from|excludes? VAT)\b", price.string, re.I)):
        return {}
    result = dict(fee=price["price"], fee_evidence=price.string)
    rest = text.replace(price[0], "", 1)
    offers = [p for p in paragraphs if CAPPED_TRAVEL.fullmatch(p)]
    if offers:
        if (len(offers) != 1 or offers[0] not in rest
                or re.search(r"\b(?:not|no longer|fee|withdrawn|suspended|closed)\b", offers[0], re.I)):
            return {}
        result.update(funding_type=["travel grant"], funding_available=True,
                      funding_scope=offers[0], funding_evidence=offers[0])
        rest = rest.replace(offers[0], "", 1)
        rest = re.sub(r"\bTravel (?:Stipends|Grants)\b", "", rest, count=1)
    if re.search(r"[€$£]|\b(?:EUR|USD|GBP|tuition|grants?|stipends?|bursaries|scholarships?|waivers?|"
                 r"fees?|funding|free|surcharge)\b", rest, re.I):
        return {}
    return result


def school_notice(page: Page, soup: BeautifulSoup, text: str, period: tuple) -> dict:
    """Reconcile enrollment notices with the one residential teaching period."""
    if not registered_single_page(page):
        return {}
    if "Type of application" in text and "Link to the application form" in text:
        return _course_application(page, soup, period) or {"attendance_unconfirmed": True}
    if not _PREPARATION.search(page.text) or not soup.h1:
        return _school_profile(page, soup, text, period)
    heading = clean_space(soup.h1.get_text(" "))
    kind = re.search(r"\b(?:spring|summer|autumn|winter|training|doctoral) school\b", heading, re.I)
    if not kind:
        return {}
    blocked = {"attendance_unconfirmed": True}
    start, end, when = period
    if (len(soup.select("h1")) != 1 or _date_ranges(page.text) != [period] or start.year != end.year
            or not 3 <= (end - start).days < 90 or heading not in page.text
            or re.findall(r"\b20\d\d\b", heading) != [str(start.year)]):
        return blocked
    paragraphs = [clean_space(p.get_text(" ")) for p in soup.select("p")]
    schools = [clean_space(h.get_text(" ")) for h in soup.select("h2")]
    titles = [s for s in schools if s.startswith(heading + ": ")] or [heading]
    prep = [p for p in paragraphs if re.match(
        rf"(?:Before|Prior to) the {kind[0]}, all participants (?:take part in|(?:must |will )?attend) an "
        + _PREPARATION.pattern, p, re.I,
    )]
    # Verify the venue independently in the date line and the teaching invitation.
    venues = [m for p in paragraphs if (m := re.fullmatch(
        rf"(?:Universität|University of) ([A-ZÀ-ÖØ-Þ][\w' -]{{1,45}}), {re.escape(when)}", p,
    ))]
    if (len(venues) != 1 or len(prep) != 1 or len(titles) != 1
            or any(value not in page.text for value in (venues[0][0], prep[0], titles[0]))
            or not re.search(rf"\b{kind[0]} at (?:the )?University of {re.escape(venues[0][1])}\b", text, re.I)):
        return blocked
    other = _PREPARATION.sub("", page.text, count=1)
    if (AMBIGUOUS_SCHEDULE.search(other) or re.search(
            r"\b(?:webinars?|distance learning|zoom|livestream|tentative|closed|instead|not in person|"
            r"no longer|withdrawn|suspended|subject to change)\b", other, re.I)
            or not (window := _school_window(page, text, paragraphs, start))
            or not (costs := _school_costs(page.text, paragraphs))):
        return blocked
    return dict(title=titles[0], mode="hybrid", mode_evidence=prep[0], location=venues[0][1],
                start_date=start, end_date=end, duration_evidence=venues[0][0], labelled_period=True,
                **window, **costs)


def _school_profile(page: Page, soup: BeautifulSoup, text: str, period: tuple) -> dict:
    """Read audience and venue only for a single dated school. Do not infer an admissions restriction."""
    start, end, span = period
    if (not soup.h1 or not ("Applicants must be" in text or page.title.startswith("Application | "))
            or not re.search(r"\b(?:spring|summer|autumn|winter|training|doctoral) schools?\b", page.title, re.I)
            or len(soup.select("h1")) != 1 or _date_ranges(page.text) != [period]
            or len(deadlines := _all_deadlines(page.text, start)) != 1 or deadlines[0][0] >= start):
        return {}
    panels = soup.select('[title="Eligibility" i], [aria-label="Eligibility" i], [id="eligibility" i]')
    if panels:
        if len(panels) != 1:
            return {}
        paragraphs = [clean_space(p.get_text(" ")) for p in panels[0].select("p")]
        # Keep priority and the exceptions for other institutions alongside the
        # primary criteria. A repeated FAQ answer must agree with the panel.
        quote = " ".join(paragraphs[:2])
        if (len(paragraphs) >= 2 and re.match(r"Applicants must be (?:currently )?enrolled\b", paragraphs[0])
                and re.search(r"\bpriority is given to\b", paragraphs[1], re.I)
                and 50 <= len(quote) <= 800 and quote in page.text and quote in text
                and text.count(quote) == text.count(paragraphs[0]) == text.count("Applicants must be")
                and not any(re.match(r"(?:However|Except|Only|Applicants must|Students must)\b", p, re.I)
                            for p in paragraphs[2:])
                and not re.search(r"\b(?:bursar\w+|funding|fees?|scholarships?|grant|waiver|tuition)\b", quote, re.I)):
            return {"eligibility": quote}
        return {}
    # A sidebar's annual description cannot establish a current venue alone.
    _, separator, name = page.title.partition(" | ")
    if (not separator or clean_space(soup.h1.get_text(" ")).casefold() != "application"
            or len(soup.select("article")) != 1 or soup.article.find("h1") is not soup.h1
            or re.search(r"\b(?:virtual|hybrid|online|remote|distance learning|optional|tentative|"
                         r"postponed|cancell?ed|closed)\b", re.sub(r"\bonline form\b", "", text, flags=re.I), re.I)):
        return {}
    venue = re.match(rf"Application ({re.escape(name)} will take place in (?:the city of )?"
                     rf"([A-Z][\w'-]{{1,45}}(?: [A-Z][\w'-]+){{0,2}}) \(([A-Z][\w -]{{1,40}})\) "
                     rf"from {re.escape(span)}\.)", clean_space(soup.article.get_text(" ")))
    if not venue or venue[1] not in page.text:
        return {}
    result = dict(location=f"{venue[2]} ({venue[3]})", mode_evidence=venue[1])
    headings = [h for h in soup.select("h2") if clean_space(h.get_text(" ")) == name]
    if len(headings) != 1:
        return result
    title = headings[0].parent if headings[0].parent.name == "a" else headings[0]
    if (p := title.find_next_sibling()) and p.name == "p":
        audience = re.fullmatch(
            rf"(?:Annual )?{(end - start).days + 1}-day [\w -]+ school in {re.escape(venue[2])} "
            r"(Teaching [^.!?]{3,115} to those studying [^.!?]{3,90}\.?)", clean_space(p.get_text(" ")),
        )
        if audience and audience[0] in page.text:
            result["eligibility"] = audience[1]
    return result


_EVENT_FIELDS = frozenset({"event from date", "event end date", "event title", "event details"})
_APPLICATION_FIELDS = frozenset({"type of application", "link to the application form", "description",
                                 "opening date", "deadline"})


def event_fields(soup: BeautifulSoup, required: frozenset = _EVENT_FIELDS) -> dict:
    """A single group of adjacent label/value pairs, in a table, definition list or CMS fields."""
    fields = {}
    group = None
    for label in soup.select("tr > th, dt, .field__label"):
        key = clean_space(label.get_text(" ")).casefold().rstrip(":").replace("start date", "from date")
        if key.startswith("description (") and key.endswith(")"):
            key = "description"
        if key not in required:
            continue
        value = label.find_next_sibling()
        parent = label.parent if label.name == "dt" else label.parent.parent
        if label.name == "dt" and parent.name == "div" and parent.parent.name == "dl":
            parent = parent.parent
        if (key in fields or not value or (group is not None and parent is not group)
                or (label.name == "dt" and value.name != "dd")
                or (label.name == "th" and value.name != "td")):
            return {}
        group = parent
        fields[key] = value
    return fields if fields.keys() == required else {}


def _course_application(page: Page, soup: BeautifulSoup, period: tuple) -> dict:
    """The visible course heading and the application metadata must name the same course."""
    main = soup.select("main, [role=main]")
    titles = soup.select("h1:not(.visually-hidden):not(.sr-only)")
    start, end, span = period
    if (len(main) != 1 or len(titles) != 1 or main[0].find("h1") is not titles[0]
            or not (fields := event_fields(main[0], _APPLICATION_FIELDS))
            or not 3 <= (end - start).days < 90 or _date_ranges(page.text) != [period]
            or AMBIGUOUS_SCHEDULE.search(page.text)
            or re.search(r"\b(?:closed|distance learning|tentative|webinars?|cancelled|withdrawn|"
                         r"additional fees?|sold out|provisional|not required|postponed|zoom|"
                         r"no longer|unavailable|suspended|exhausted)\b", page.text, re.I)):
        return {}
    title = clean_space(titles[0].get_text(" "))
    values = {k: clean_space(v.get_text(" ")) for k, v in fields.items()}
    text = values["description"]
    links = fields["link to the application form"].select("a[href]")
    if (title != values["type of application"] or title != re.split(" [·|–] ", page.title)[0]
            or not title.lower().endswith(" course") or text not in page.text or len(links) != 1
            or any(node.find_next_sibling("dd") for node in fields.values() if node.parent.name == "div")
            or values["link to the application form"].casefold() not in {"apply here", "apply now", "apply"}):
        return {}
    link = links[0]
    url = link["href"]
    if (not _usable(url) or urlsplit(url).netloc != urlsplit(page.url).netloc
            or urlsplit(url).path.rstrip("/").split("/")[-1] != re.sub(r"\W+", "-", title.casefold())
            or link.has_attr("disabled") or link.get("aria-disabled") == "true" or "disabled" in link.get("class", [])):
        return {}
    due = re.fullmatch(rf"(?:({_WEEKDAY}) )?({_NAMED_DATE})", values["deadline"], re.I)
    opening = "Opening date " + values["opening date"]
    proof = "Deadline " + values["deadline"]
    if (not due or not re.fullmatch(_NAMED_DATE, values["opening date"], re.I)
            or not (opens := _safe_parse_date(values["opening date"])) or not (deadline := _safe_parse_date(due[2]))
            or not opens < deadline < start or (due[1] and due[1].casefold() != _WEEKDAYS[deadline.weekday()])
            or opening not in page.text or proof not in page.text or _all_deadlines(page.text, start) != [(deadline, proof)]):
        return {}
    intro = re.match(rf"From {re.escape(span)}, (?:the )?([A-Z][\w -]{{1,55}} Laboratory) will (?:hold|offer) "
                     r"a hands-on training course [^.]{10,350}\.", text)
    practice = re.search(r"\bthe course includes [^.]{1,80}laboratory practicals[^.]{1,140}field trip\.", text, re.I)
    if (not intro or not practice or not (terms := _residential_terms(text, intro[1]))
            or len(re.findall(r"[€£$]|\b(?:USD|EUR|GBP|CHF)\b", page.text)) != 1):
        return {}
    # A participant might travel through a city other than the teaching site.
    # Require the same city in the host laboratory's affiliation.
    host = re.search(rf"\b{re.escape(intro[1])} \([^()]+ (?:at|of|in) {re.escape(terms['location'])}\)", text)
    if not host:
        return {}
    partnership = re.search(rf"\bcollaboration between (?:the )?({re.escape(host[0])} and [^.]+)\.", text)
    return dict(title=title, organizer=partnership[1] if partnership else host[0],
                application_link=url, application_opens=opens, opening_evidence=opening,
                deadline=deadline, deadline_evidence=proof, mode="in-person", summary=intro[0], **terms)


def _residential_terms(text: str, lab: str) -> dict:
    """Paid accommodation beside the teaching lab and travel to the host city are not bursaries."""
    fee = RESIDENTIAL_PRICE.search(text)
    lodging = re.search(
        r"\baccommodation (?:\([^()]{1,45}\) )?will be provided at the [\w -]{2,55}, "
        rf"(?:adjacent|next) to the {re.escape(lab)} building\b", text,
    )
    travel = PARTICIPANT_FARE.search(text)
    aid = re.search(r"\bA limited number of bursaries will be available [^.]{5,80}only for students "
                    r"[^.]{5,155}\bin their application\.", text)
    if (not all((fee, lodging, travel, aid)) or not fee.end() < lodging.start() < travel.start() < aid.start()
            or text.count("bursaries") != 1 or re.search(r"\b(?:never|not|no longer|formerly|only if|"
                                                         r"previously|unavailable|extra|per day)\b", text, re.I)):
        return {}
    return dict(fee=fee["price"], fee_evidence=text[fee.start():travel.end()], location=travel["city"],
                mode_evidence=text[lodging.start():travel.end()], funding_type=["bursary"], funding_available=True,
                funding_evidence=aid[0], funding_scope=aid[0])
