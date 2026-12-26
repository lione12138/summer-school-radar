"""Resolve a dated announcement to its actual call without following another hop."""
from __future__ import annotations

from base64 import b64decode
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .date_extraction import _DATED_OPENING, _all_deadlines, _date_ranges, _jsonld_events, application_opening
from .discovery_filter import _named_title
from .edition_links import _AMBIGUOUS, _YEAR, _teaching_dates_agree, _usable, _words
from .evidence import record_origin
from .extract import _applications_not_open
from .fee_extraction import _PARTICIPATION_CHARGE, _extract_fee
from .linked_fields import _conflict, closed_call
from .models import Candidate, Page
from .programme_scope import PROGRAMME_RE
from .run_date import current_date
from .utils import clean_space


@dataclass(frozen=True)
class Application:
    name: str
    url: str
    notice: str
    shared_button: str = ""


def _visible(page: Page):
    soup = BeautifulSoup(page.html, "html.parser")
    for node in soup.select("nav, footer, aside, del, s, template, noscript, [hidden], [aria-hidden=true]"):
        node.decompose()
    for node in soup.find_all(style=re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)):
        node.decompose()
    for node in soup.select("a[href], h1, h2, h3"):
        text = clean_space(node.get_text(" "))
        if not text or text not in page.text:
            continue
        try:
            yield node.name, text, urljoin(page.url, node["href"].strip()) if node.name == "a" else ""
        except ValueError:
            continue


def _same_dates(page: Page, row: Candidate, *, optional: bool = False) -> bool:
    dates = row.start_date, row.end_date
    ranges = _date_ranges(page.text)
    try:
        events = _jsonld_events(page.html)
    except RecursionError:
        return False
    return ((optional and not ranges or len(ranges) == 1 and ranges[0][:2] == dates)
            and not _AMBIGUOUS.search(page.text)
            and not closed_call(page.text) and not _applications_not_open(page.text)
            and _teaching_dates_agree(page, *dates)
            and all(not event["sessions"] and (event["start_date"], event["end_date"]) == dates
                    for event in events))


def _consistent_terms(text: str, row: Candidate) -> bool:
    """The destination may veto a claim, never silently change its terms."""
    if any(day != row.deadline for day, _ in _all_deadlines(text, event_start=row.start_date)):
        return False
    if _DATED_OPENING.search(text):
        opening = application_opening(text, row.deadline)
        if (not opening or opening[0] > current_date()
                or row.application_opens and opening[0] != row.application_opens):
            return False
    # An online submission requirement says nothing about attendance.
    teaching = re.sub(r"\b(?:apply|register|(?:registration|applications?|submissions?) (?:is|are)) "
                      r"(?:online only|exclusively online)\b", "", text, flags=re.I)
    if re.search(r"\b(?:fully online|online[- ]only|exclusively online|online exclusively|"
                 r"virtual[- ]only|entirely (?:online|virtual))\b", teaching, re.I):
        return False
    # An absent price on the announcement cannot hide a known fee on the
    # application page. Do not pick one of several prices or convert currencies.
    fee = _extract_fee(text)
    if fee and fee.casefold() != row.fee.casefold():
        return False
    if row.fee_eur != 0 and re.search(
        r"\b(?:attendance|participation|registration|tuition) (?:is|will be) free\b", text, re.I,
    ):
        return False
    charges = _PARTICIPATION_CHARGE.findall(text)
    return not charges or len(charges) == 1 and bool(re.search(r"\d", fee))


def _form_url(page: Page, url: str) -> bool:
    if not _usable(url):
        return False
    host = urlsplit(page.url).hostname.removeprefix("www.")
    target = urlsplit(url)
    service, _, domain = target.hostname.partition(".")
    return bool(re.fullmatch(r"/apps/forms/s/[a-zA-Z0-9_-]{16,64}/?", target.path)
                and (target.hostname == host or domain == host and service and "." in host))


def application_target(page: Page, row: Candidate) -> Application | None:
    if (row.application_link != page.url or row.title != page.title or row.deadline_status != "open"
            or not row.deadline or not row.start_date or not row.end_date or row.deadline > row.start_date
            or page.stale_if_error or page.source.layer != "discovery" or not _usable(page.url)
            or page.source.url.rstrip("/") != page.url.rstrip("/")):
        return None
    title = _words(page.title)
    name = title.removeprefix("call for applications ").removesuffix(" applications now open")
    if (name == title or not name.endswith(f" {row.start_date.year}") or not _named_title(name)
            or not PROGRAMME_RE.search(name) or len(_YEAR.findall(name)) != 1 or not _same_dates(page, row)):
        return None
    nodes = list(_visible(page))
    if ("h1", page.title, "") not in nodes:
        return None
    links = [(text, url) for tag, text, url in nodes if tag == "a"]
    # A template placeholder cannot authorize a form request. A second,
    # visible CTA must independently name the very same public endpoint.
    placeholders = {u for t, u in links if _words(t) == "insert link to application form here"}
    forms = {u for t, u in links if _words(t) in {"apply now", "apply here", "application form"}}
    if ("insert link to application form here" in page.text.casefold() or placeholders
            or any(_form_url(page, url) for url in forms)):
        url = next(iter(forms)) if len(forms) == 1 else ""
        valid = placeholders <= forms and _form_url(page, url)
        return Application(name, url if valid else "", "")

    calls = {url: text for text, url in links
             if _words(text) in {f"find out more and apply for {name}", f"apply for {name}"}}
    buttons = {url for text, url in links if _words(text) in {"applications", "apply now", "apply here"}}
    if len(calls) == len(buttons) == 1:
        url, quote = next(iter(calls.items()))
        button = buttons.pop()
        if (_usable(url) and _usable(button) and urlsplit(page.url).netloc == urlsplit(url).netloc
                and urlsplit(button).path.strip("/") and len({url, button, page.url}) == 3):
            return Application(name, url, quote, button)
    return Application(name, "", "") if calls else None


def _uploads(page: Page, form: Page, name: str, row: Candidate) -> str:
    """Use only public Nextcloud form metadata. Never read answers or submit a form."""
    soup = BeautifulSoup(form.html, "html.parser")

    def state(key):
        [item] = soup.select(f"input#initial-state-forms-{key}")
        return json.loads(b64decode(item["value"], validate=True))

    try:
        data = state("form")
        if (state("shareHash") != form.url.rstrip("/").rsplit("/", 1)[-1]
                or data["canSubmit"] is not True or data["isMaxSubmissionsReached"] is not False
                or any(type(data[key]) is not int or data[key] != 0 for key in ("state", "opens", "expires"))
                or type(data["created"]) is not int or not isinstance(data["questions"], list)
                or _words(data["title"]) != name.rsplit(" ", 1)[0] + " application"
                or data["title"] not in form.text or form.title != "Forms · " + data["title"]):
            return ""
        updated = data.get("lastUpdated", data["created"])
        if (type(updated) is not int or updated < data["created"]
                or datetime.fromtimestamp(updated, timezone.utc).date() > current_date()):
            return ""
        created = datetime.fromtimestamp(data["created"], timezone.utc).date()
        if created.year < row.start_date.year - 1:
            return ""
        # The public share token is distinct from the internal form hash.
        # When record IDs are present every question must belong to this form.
        fields = []
        descriptions = [data.get("description", "")]
        for q in data["questions"]:
            if (("id" in data or "formId" in q) and (
                    type(data["id"]) is not int or type(q["formId"]) is not int or q["formId"] != data["id"])):
                return ""
            if type(q["isRequired"]) is not bool or not isinstance(q["type"], str):
                return ""
            descriptions.extend((q["text"], q.get("description", "")))
            if q["type"] == "file" and q["isRequired"]:
                fields.append(clean_space(q["text"]))
        # These labels are only a veto. They never supply a public quote.
        metadata = clean_space(". ".join(descriptions))
        edition = re.compile(rf"\b{re.escape(name.rsplit(' ', 1)[0])} (20\d\d)\b")
        if (len(metadata) > 16_000 or closed_call(metadata) or _applications_not_open(metadata)
                or not _consistent_terms(metadata, row)
                or any((first, last) != (row.start_date, row.end_date) for first, last, _ in _date_ranges(metadata))
                or any(year != name[-4:] for year in edition.findall(_words(metadata)))):
            return ""
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError, OSError):
        return ""
    # A generic title without an edition year cannot identify a form by
    # itself. Require all mandatory files, including a distinctive assignment.
    if not (3 <= len(set(fields)) == len(fields) <= 6 and any(len(f.split()) >= 3 for f in fields)
            and all(1 < len(f) < 80 for f in fields)):
        return ""
    quote = "Application materials: " + ", ".join(fields)
    found = re.search(re.escape(quote) + r"(?!\w|\s*[,;+&]|\s+and\b)", page.text, re.I)
    return found[0] if found else ""


def connect_application(row: Candidate, parent: Page, target: Application, child: Page) -> Candidate:
    if (child.stale_if_error or child.source.layer != "discovery"
            or child.url.rstrip("/") != target.url.rstrip("/") or child.source.url.rstrip("/") != target.url.rstrip("/")
            or not _same_dates(child, row, optional=not target.shared_button)):
        return row
    if target.shared_button:
        nodes = list(_visible(child))
        headings = {_words(text).removesuffix(" at a glance") for tag, text, _ in nodes if tag != "a"}
        buttons = {(text, url) for tag, text, url in nodes if tag == "a" and _words(text) in {"apply here", "apply now"}}
        stem = target.name.rsplit(" ", 1)[0]
        if (target.name not in headings or len(buttons) != 1
                or not _words(child.title).startswith(stem + " ")
                or [t for tag, t, _ in nodes if tag == "h1"] != [child.title]
                or any(_YEAR.search(h) and PROGRAMME_RE.search(h) and h not in {target.name, _words(child.title)}
                       for h in headings)
                or _YEAR.findall(child.title) != [str(row.start_date.year)]):
            return row
        route, button = buttons.pop()
        if button != target.shared_button:
            return row
        notice = target.notice
        exhausted = re.search(r"\b(?:bursaries|scholarships|grants)\b[^.]{0,200}?\b(?:taken up|"
                              r"exhausted|fully allocated|no longer available)\b", child.text, re.I)
        if exhausted and row.funding_available:
            return _conflict(row, child, exhausted[0])
    else:
        notice = _uploads(parent, child, target.name, row)
        if not notice:
            return row
        route = child.title.removeprefix("Forms · ")
    # A more specific contradiction (e.g. exhausted grants) takes precedence
    # above. Otherwise require an unambiguous cutoff on the announcement.
    deadlines = _all_deadlines(parent.text, event_start=row.start_date)
    if len(deadlines) != 1 or deadlines[0][0] != row.deadline or not _consistent_terms(child.text, row):
        return row
    cutoff = deadlines[0][1]
    if not cutoff or not row.deadline_evidence.startswith(cutoff) or not row.duration_evidence:
        return row
    result = deepcopy(row)
    result.application_link, result.discovery_verified = child.url, False
    result.deadline_evidence = cutoff
    for key, text in (("deadline", cutoff), ("duration", row.duration_evidence),
                      ("application_notice", notice), ("application_link", route)):
        record_origin(result, key, child.url if key == "application_link" else parent.url)
        result.evidence_excerpts[key] = text
    return result
