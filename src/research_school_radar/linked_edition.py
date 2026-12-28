"""Identify the active official edition behind a multi-year school index."""
from __future__ import annotations

import re
from urllib.parse import urljoin, urlsplit

from .date_extraction import _all_deadlines, _date_ranges, _safe_parse_date
from .edition_links import _links, _words, visible_programme_html
from .evidence import record_origin
from .extract import extract_candidate
from .fee_extraction import _fee_to_eur
from .models import Candidate, Page
from .utils import clean_space


_CALL = re.compile(r"(?:applications?|registrations?) (?:now )?open\b")
_STOP = re.compile(r"\b(?:closed|sold out|waitlist|postponed|cancell?ed|withdrawn|extended|"
                   r"online only|fully online|virtual|hybrid|remote participation)\b", re.I)
_PRICE = r"€\d{1,3}(?:,\d{3})*|€\d{4,5}"
_REDUCTION = re.compile(
    rf"The participation fee is ({_PRICE})\s*\. (?:With the support of [^,]+, )?"
    rf"[\w .-]{{2,90}} offers partial scholarships of ({_PRICE}) each, reducing the fee to ({_PRICE}) "
    r"for selected applicants\. Full scholarships are unavailable\."
)


def _application_form(doc, url: str) -> bool:
    forms = doc.select("form[method=post]")
    if len(forms) != 1:
        return False
    form = forms[0]
    active = ":not([disabled]):not([aria-disabled=true])"
    try:
        action = urlsplit(urljoin(url, form.get("action", "")))
    except ValueError:
        return False
    return bool(action._replace(query="", fragment="").geturl() == url and not form.select("fieldset[disabled]")
                and form.select_one("input[type=email]" + active)
                and any(clean_space(b.get_text(" ")).lower() == "submit application"
                        for b in form.select("button[type=submit]" + active)))


def current_edition(root: Page, details: Page, profile: dict) -> Candidate | None:
    """Do not transfer fees or dates from the index. Re-extract the entire dated page."""
    index, doc = map(visible_programme_html, (root, details))
    headings = [clean_space(h.get_text(" ")) for h in doc.select("h1")]
    if len(headings) != 1 or not (name := re.fullmatch(
            r"((?:Summer|Winter|Autumn|Spring|Training) School) (20\d\d)", headings[0])):
        return None
    school, year = name.groups()
    if (not root.source.name.endswith(" " + school)
            or _words(urlsplit(details.url).path.rstrip("/").split("/")[-1]) != _words(name[0])):
        return None
    if (root.url, _words(school)) not in set(_links(details, soup=doc)):
        return None
    calls = {(url, label) for url, label in _links(root, soup=index) if _CALL.match(label)}
    active_links = [a for a in index.select("a[href]") if _CALL.match(_words(a.get_text(" ")))]
    text = clean_space(doc.get_text(" "))
    ranges = _date_ranges(text)
    if (len(calls) != 1 or len(active_links) != 1 or active_links[0].get("aria-disabled") == "true"
            or re.search(rf"\b(?:Applications|Registrations) closed {re.escape(name[0])}\b",
                         clean_space(index.get_text(" ")), re.I)
            or active_links[0].has_attr("disabled") or _STOP.search(root.title) or len(ranges) != 1
            or _STOP.search(text) or not _application_form(doc, details.url)
            or not re.search(r"\b(?:Applications|Registrations) open " + re.escape(name[0]) + r"\b", text)):
        return None
    start, end, span = ranges[0]
    url, label = calls.pop()
    venue = re.search(re.escape(span) + r", ([A-Z][\w -]{1,42} \([A-Z][\w -]{1,35}\))", text)
    residence = re.search(r"\b(?:accommodation|lodging), from (\d{1,2}) to (\d{1,2} \w+ 20\d\d)\b", text, re.I)
    if (url != details.url or _CALL.sub("", label).strip() != _words(f"{name[0]} {span}")
            or str(start.year) != year or start.year != end.year or not venue
            or not residence or _safe_parse_date(residence[2]) != end or int(residence[1]) != start.day
            or start.month != end.month):
        return None
    row = extract_candidate(details, profile)
    if (not row or row.source_conflicts or row.sessions or row.mode != "in-person"
            or row.start_date != start or row.end_date != end or not row.deadline or row.deadline >= start
            or row.application_link != details.url or row.deadline_status != "open"
            or _all_deadlines(text) != [(row.deadline, row.deadline_evidence)]):
        return None
    # Compare the application section separately. Earlier visa advice is not a cutoff.
    dates = re.findall(r"\bdeadline to apply is (\w+ \d{1,2})(?:st|nd|rd|th)?\s*\.", text, re.I)
    if len(dates) != 1 or _safe_parse_date(f"{dates[0]}, {year}") != row.deadline:
        return None
    prices = [m for p in doc.select("p") if (m := _REDUCTION.fullmatch(clean_space(p.get_text(" "))))]
    if len(prices) != 1 or re.search(r"[€$£]", text.replace(prices[0][0], "", 1)):
        return None
    price = prices[0]
    amount, aid, balance = [_fee_to_eur(value, profile) for value in price.groups()]
    if not (amount and aid and balance and row.fee_eur == amount == aid + balance):
        return None
    row.title = f"{root.source.name} {year}"
    row.location, row.mode_evidence = venue[1], residence[0]
    row.fee, row.fee_evidence = price[1], price[0]
    row.funding_available, row.funding_type = True, ["partial scholarship"]
    row.funding_evidence = row.funding_scope = price[0]
    row.source_url = root.url
    for field in ("deadline", "duration", "start_date", "end_date", "location", "mode", "fee", "funding",
                  "organizer", "summary", "eligibility", "application_link"):
        record_origin(row, field, details.url)
    row.evidence_excerpts["location"] = venue[0]
    return row
