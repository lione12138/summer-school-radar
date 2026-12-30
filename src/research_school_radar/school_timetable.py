"""Reconcile a short school banner, dated classroom timetable and registration form."""
from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
import re
from urllib.parse import urljoin

from .affiliate_fees import verified_tariff
from .date_extraction import _all_deadlines, _date_ranges, _jsonld_events, _MONTH_NAME, _safe_parse_date, _WEEKDAYS
from .edition_links import _links, _words, visible_programme_html
from .evidence import record_origin
from .models import Candidate, Page
from .utils import clean_space


_BANNER = re.compile(
    rf"(\d{{1,2}}) [–-] (\d{{1,2}}) ({_MONTH_NAME}) (20\d\d), "
    r"((?:[A-Z][\w -]* )?University of [A-Z][\w -]+), ([A-Z][\w -]+), ([A-Z][\w -]+)"
)
_STOP = re.compile(
    r"\b(?:closed|sold out|extended|postponed|cancell?ed|waitlist|pending|provisional|tentative|"
    r"remote|virtual|online|hybrid(?! (?:nano)?materials\b)|optional|scholarships?|funding|"
    r"grants?|financial aid|free of charge|waivers?|discounts?|tuition|apply by|applications? (?:due|open)|"
    r"subject to change|no longer|not accepting|fully booked|withdrawn|additional (?:fee|charge)|"
    r"(?:application|registration)s? (?:will |now )?(?:close|end)s?)\b", re.I,
)
_CLOCK = r"(?:[01]\d|2[0-3]):[0-5]\d"
_LAB = re.compile(rf"\b({_CLOCK}) [–-] ({_CLOCK}) Practical work \(lab course\)")


def _text(node) -> str:
    return clean_space(node.get_text(" "))


def _form(doc, url: str) -> bool:
    forms = doc.select("form[method=post]")
    if len(forms) != 1:
        return False
    form, = forms
    try:
        action = urljoin(url, form.get("action", "")).partition("#")[0]
    except ValueError:
        return False
    return bool(action == url and not form.has_attr("disabled") and form.get("aria-disabled") != "true"
                and not form.select("[disabled], [aria-disabled=true], [formaction]")
                and form.select_one("input[type=email]") and form.select_one("input[type=file]")
                and form.select_one("input[type=submit],button[type=submit]")
                and (heading := form.find_previous(["h1", "h2", "h3"])) and _text(heading) == "Application form")


def _timetable(doc, start: date, end: date, month: str) -> str:
    """Require one dated table entry per day in order, checked against its weekday."""
    dates = [_text(cell) for cell in doc.select("table td, table th")
             if re.search(rf"\b\d{{1,2}} {_MONTH_NAME}\b", _text(cell))]
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    if dates != [f"{_WEEKDAYS[d.weekday()].title()} {d.day} {month}" for d in days]:
        return ""
    tables = clean_space(" ".join(_text(table) for table in doc.select("table")))
    last = tables.partition(dates[-1])[2]
    proof = _LAB.search(last)
    if not proof or proof[1] >= proof[2] or not tables.endswith("Closing Session"):
        return ""
    # Keep an explicit excursion expense on its own genuine schedule quote.
    if "Own cost" in tables:
        trip = re.search(r"\bExcursion to [^*]{2,90} \* \* Own cost\b", tables)
        if (not trip or not (practical := _LAB.search(tables, trip.end(), trip.end() + 120))
                or practical[1] >= practical[2]):
            return ""
        return tables[trip.start():practical.end()]
    return proof[0]


def _linked(doc, label: str, target: str) -> bool:
    actions = [a for a in doc.select("a[href]") if _text(a).casefold() == label]
    return bool(actions and all(a["href"] == target and not a.has_attr("disabled")
                                and a.get("aria-disabled") != "true" for a in actions))


def school_timetable(root: Page, application: Page, schedule: Page, row: Candidate) -> Candidate | None:
    """Use only the two explicitly registered documents of an otherwise undated record."""
    if (row.start_date or row.end_date or row.duration_days or not row.deadline or row.sessions
            or row.fee or row.fee_eur is not None or row.source_conflicts or row.funding_evidence
            or row.funding_available or row.application_opens or row.mode == "online"):
        return None
    name = root.title.removesuffix(" – Summer school")
    if (name == root.title or len(name) < 15 or application.title != "Registration – " + name
            or schedule.title != "Course Schedule – " + name):
        return None
    pages = (root, application, schedule)
    home, form, calendar = (visible_programme_html(p, keep_navigation=True) for p in pages)
    if (not _linked(home, "registration", application.url) or not _linked(home, "join us now!", application.url)
            or not _linked(home, "course schedule", schedule.url) or not _linked(form, "home", root.url)
            or not _linked(calendar, "home", root.url)):
        return None
    for doc in (home, form, calendar):
        for nav in doc.select("nav"):
            nav.decompose()
    if not _form(form, application.url) or not _linked(home, "registration", application.url):
        return None
    headings = [_text(h) for h in home.select("h1,h2,h3,h4") if _text(h)]
    if (len(headings) < 5 or headings[4] != "Welcome" or len(home.select("h1")) != 1
            or not (edition := re.fullmatch(r"([\w-]{3,20}) (20\d\d)", headings[0]))
            or not (span := _BANNER.fullmatch(headings[2])) or edition[2] != span[4]):
        return None
    first, last, month, year, host, city, country = span.groups()
    start, end = (_safe_parse_date(f"{day} {month} {year}") for day in (first, last))
    if (not start or not end or not row.deadline < start < end or str(row.deadline.year) != year
            or root.source.name != f"{host} {edition[1]} Summer School"
            or _all_deadlines(root.text) != [(row.deadline, headings[3])]
            or row.deadline_evidence != headings[3] or not headings[3].startswith("Registration Deadline: ")):
        return None
    text = _text(home)
    welcome = re.search(r"\bwelcome you to the (Summer School on [^.]{15,170})\. "
                        r"(This program brings together students and researchers [^.]{25,320}\.)", text)
    audience = re.search(r"\bThe " + re.escape(edition[1]) + r" summer school has been developed for [^.]{10,240}\.", text)
    if (not welcome or _words(welcome[1]) != "summer school on " + _words(headings[1])
            or not audience or f"stay in the beautiful city of {city}." not in text
            or not (lab := _timetable(calendar, start, end, month))):
        return None
    price_text = _text(form).partition("Fees for attending the Programme run into: ")[2].partition(" Payment options:")[0]
    rates = verified_tariff(price_text)
    if (not rates or rates["city"] != city or not (due := _safe_parse_date(rates["due"]))
            or not row.deadline <= due < start):
        return None
    for page, doc in zip(pages, (home, form, calendar)):
        body = _text(doc)
        rest = page.text.replace(price_text, "", 1).replace(headings[3], "", 1).replace(lab, "", 1)
        if (_jsonld_events(page.html) or _date_ranges(body)
                or any(y != year for y in re.findall(r"\b20\d\d\b", body))
                or _STOP.search(page.text) or re.search(r"[€£$]|\b(?:deadline|EUR|USD|GBP|own cost)\b", rest, re.I)):
            return None
    candidate = replace(row, title=f"{edition[0]} {welcome[1]}", organizer=host,
                        start_date=start, end_date=end, duration_days=(end - start).days + 1,
                        duration_evidence=span[0], location=f"{city}, {country}", mode="in-person",
                        mode_evidence=lab, summary=welcome[2], eligibility=audience[0],
                        fee="€" + rates["normal"], fee_eur=float(rates["normal"]), fee_evidence=price_text,
                        application_link=application.url, evidence_excerpts={"location": span[0]})
    for field in ("fee", "application_link"):
        record_origin(candidate, field, application.url)
    record_origin(candidate, "mode", schedule.url)
    record_origin(candidate, "location", root.url)
    return candidate


def registration_calendar(root: Page, registration: Page, row: Candidate) -> Candidate | None:
    """Match a date-first announcement to the numeric cutoff on its registration page."""
    from .extract import _applications_closed, _applications_not_open, _deadline_status
    from .run_date import current_date

    if (row.sessions or row.source_conflicts or not row.start_date or not row.end_date
            or row.deadline or row.deadline_status == "closed" or row.fee_eur != 0
            or row.funding_available or registration.url not in {url for url, _ in _links(root)}):
        return None
    main, form = map(visible_programme_html, (root, registration))
    text, details = (clean_space(doc.get_text(" ")) for doc in (main, form))
    combined = text + " " + details
    if (_applications_closed(combined) or _applications_not_open(combined)
            or re.search(r"\b(?:cancelled|postponed|closed|fully booked|waitlist|online.only|"
                         r"hybrid|virtual|non.refundable|tuition fee)\b", combined, re.I)
            or _jsonld_events(root.html) or _jsonld_events(registration.html)
            or _date_ranges(details) or len(_date_ranges(text)) != 1):
        return None
    named = rf"{_MONTH_NAME} \d{{1,2}}, 20\d\d"
    openings = list(re.finditer(rf"\b({named})\s*:\s*Applications for registration are officially open!", text))
    cutoffs = list(re.finditer(rf"\b({named})\s*:\s*Application for registration deadline"
                              r"(?: \(or before due to limited availability\))?", text))
    if len(openings) != 1 or len(cutoffs) != 1 or combined.count("Application for registration deadline") != 2:
        return None
    opening, deadline = _safe_parse_date(openings[0][1]), _safe_parse_date(cutoffs[0][1])
    if (not opening or not deadline or not opening < deadline < row.start_date
            or f"Application for registration deadline {deadline:%d/%m/%Y}" not in details
            or [d for d, _ in _all_deadlines(details)] != [deadline]
            or any(d != deadline for d, _ in _all_deadlines(text))):
        return None
    # Require the live application control, not a cancellation or survey link.
    links = [a for a in form.select("a[href]") if clean_space(a.get_text(" ")).lower() == "google form"]
    if (len(links) != 1 or links[0].has_attr("disabled") or links[0].get("aria-disabled") == "true"
            or not re.fullmatch(r"https://docs\.google\.com/forms/d/e/[\w-]+/viewform(?:\?[^# ]*)?", links[0]["href"])):
        return None
    period = re.escape(row.duration_evidence)
    event = re.search(rf"\bThe (\d+(?:st|nd|rd|th) [\w -]{{2,65}} School) \({period}\)", text)
    venue = re.search(rf"{period} ([A-Z][\w'-]+) about In {_MONTH_NAME} (20\d\d), "
                      r"the (University of \1) will host\b", text)
    fees = re.search(r"the registration is free of charge\. It includes [^.]{1,160}\. "
                     r"It does not include: [^.]{1,220}\.", text)
    audience = re.search(r"Attendees from all countries are welcome\. Master degree is a basic requirement\.", details)
    mode = re.search(r"\bforward to meeting you in person[!.]", details)
    closing = re.search(r"Participants who also attend the closing lecture on the (\d+)(?:st|nd|rd|th) "
                        rf"({_MONTH_NAME}), receive \d+ additional Credits?", text)
    if (not event or not venue or int(venue[2]) != row.start_date.year or not audience or not mode
            or not fees or fees[0] not in details or not closing or closing[0] not in details
            or _safe_parse_date(f"{closing[1]} {closing[2]} {row.end_date.year}") != row.end_date):
        return None
    result = replace(row, title=event[1], organizer=venue[3], location=venue[1], mode="in-person",
                     mode_evidence=mode[0], deadline=deadline, deadline_evidence=cutoffs[0][0],
                     application_opens=opening, opening_evidence=openings[0][0],
                     deadline_status="not_open" if opening > current_date(date.today) else _deadline_status(deadline),
                     application_link=registration.url, eligibility=audience[0], fee_evidence=fees[0],
                     summary=f"{row.summary} {closing[0]}.", evidence_excerpts={"location": venue[0]})
    for field in ("mode", "eligibility", "application_link"):
        record_origin(result, field, registration.url)
    return result
