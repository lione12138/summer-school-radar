"""Verify shared, dated mastheads on single-programme sites without an edition slug."""
from __future__ import annotations

from datetime import date
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .date_extraction import _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date, application_opening
from .discovery_filter import _named_title
from .edition_links import _AMBIGUOUS, _YEAR, _links, _role, _usable, _words
from .evidence import record_origin
from .extract import _applications_not_open, _deadline_status_from_text
from .linked_costs import cost_fields, external_fee_table
from .linked_fields import _eligibility, apply_supplement, closed_call, missing_roles
from .models import Candidate, Page
from .programme_scope import PROGRAMME_RE
from .run_date import current_date
from .session_extraction import extract_programme_sessions
from .utils import clean_space


_APPLY = {"apply", "apply now", "apply here", "apply online", "application form"}


def _text(node) -> str:
    return clean_space(node.get_text(" "))


def _header(page: Page, row: Candidate, soup: BeautifulSoup, *, child: bool) -> str:
    """The shared CTA is an identity check only. Never follow it or expose it as evidence."""
    if (page.stale_if_error or page.source.layer != "discovery" or not _usable(page.url)
            or len(soup.select("h1")) != 1 or _AMBIGUOUS.search(page.text) or closed_call(page.text)
            or re.search(r"\b(?:online.only|fully online|hybrid|(?:session|track|cohort) [12AB])\b", page.text, re.I)):
        return ""
    heading = soup.h1
    if (heading.find_parent(["footer", "nav", "template", "aside", "del"]) or heading.find_parent(hidden=True)
            or heading.find_parent(attrs={"aria-hidden": "true"})):
        return ""
    if child:
        body = re.sub(r"©\s*20\d\d", "", page.text)
        for cutoff, quote in _all_deadlines(body):
            if cutoff == row.deadline:
                body = body.replace(quote, "", 1)
        if set(_YEAR.findall(body)) - {str(row.start_date.year)} or _applications_not_open(body):
            return ""
        hidden = soup.select('[hidden], [aria-hidden="true"], del, s, template')
        hidden.extend(soup.find_all(style=re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)))
        if any(len(_text(node)) >= 3 and _text(node) in page.text for node in hidden):
            return ""
    block = heading.parent
    if block.name in {"html", "body", "[document]"} or block.select_one(
        '[hidden], [aria-hidden="true"], del, s, template, [style*="display:none" i], [style*="display: none" i]'
    ):
        return ""
    lines = [_text(node) for node in block.find_all(recursive=False)]
    if (not lines or lines[0] != (page.title if child else row.title)
            or (child and lines[1:2] != [row.title]) or lines.count(row.title) != 1
            or not all(value in page.text for value in (row.title, row.organizer, row.duration_evidence))
            or not any(lines[i:i+2] == [row.organizer, row.duration_evidence] for i in range(1, len(lines)))):
        return ""
    for h in soup.select("h2, h3, h4"):
        label = _text(h)
        if (PROGRAMME_RE.search(label) and _words(label) != _words(row.title)
                or any(y != str(row.start_date.year) for y in _YEAR.findall(label))):
            return ""
    intervals = _date_ranges(page.text)
    if (len(intervals) != 1 or intervals[0][:2] != (row.start_date, row.end_date)
            or any(event["sessions"] or (event["start_date"], event["end_date"]) != intervals[0][:2]
                   for event in _jsonld_events(page.html))
            or extract_programme_sessions(page.text, page.html)
            or _deadline_status_from_text(page.text, row.deadline) != "open"):
        return ""
    opening = application_opening(page.text, row.deadline)
    if opening and opening[0] > current_date():
        return ""
    try:
        buttons = [a for a in soup.select("a[href]") if _words(_text(a)) in _APPLY]
        links = {urljoin(page.url, a["href"]) for a in buttons}
        if len(links) == 1 and any(block in a.parents for a in buttons):
            link = links.pop()
            if _usable(link) and urlsplit(link).path.strip("/") and link != page.url:
                return link
    except ValueError:
        pass
    return ""


def _cutoff(parent: Page, row: Candidate) -> tuple[str, date | None] | None:
    dates = sorted(_all_deadlines(parent.text))
    if (not 1 <= len(dates) <= 2 or dates[0][0] != row.deadline
            or not re.match(r"application deadline\b", dates[0][1], re.I)
            or not row.deadline_evidence.startswith(dates[0][1])
            or re.search(r"\b(?:early[- ]bird|scholarship|funding|priority|visa|international|local)\s*$",
                         parent.text.partition(dates[0][1])[0], re.I)):
        return None
    if len(dates) == 1:
        return dates[0][1], None
    # Only a demonstrably post-selection registration can be later.
    if (row.deadline < dates[1][0] < row.start_date
            and re.match(r"registration deadline\b", dates[1][1], re.I)
            and re.search(r"\b(?:successful|accepted) applicants\b[^.]{0,65}\bregistration\b", parent.text, re.I)):
        return dates[0][1], dates[1][0]
    return None


def heading_targets(parent: Page, row: Candidate) -> dict[str, str]:
    if (urlsplit(parent.url).path not in {"", "/"} or parent.url.rstrip("/") != row.source_url.rstrip("/")
            or not row.organizer or not row.start_date or not row.end_date or not row.deadline
            or not current_date() <= row.deadline <= row.start_date <= row.end_date
            or row.start_date.year != row.end_date.year or str(row.start_date.year) not in row.duration_evidence
            or row.deadline_status != "open" or not PROGRAMME_RE.search(row.title)
            or not _named_title(row.title) or not _words(parent.title).startswith(_words(row.title)) or not _cutoff(parent, row)
            or not _header(parent, row, BeautifulSoup(parent.html, "html.parser"), child=False)):
        return {}
    targets = {}
    for url, label in _links(parent):
        path = urlsplit(url).path.strip("/")
        if "/" in path:
            continue
        role = _role(path)
        if path in {"application", "applications"} and label in {"information fees", "application fees"}:
            role = "fees"
        elif role != _role(label):
            continue
        if role in {"fees", "funding", "eligibility"}:
            targets.setdefault(role, {})[url.rstrip("/")] = url
    return {key: next(iter(urls.values())) for key, urls in targets.items() if len(urls) == 1}


def _venue(soup: BeautifulSoup, child: Page) -> dict:
    headings = [h for h in soup.select("h2, h3") if _words(_text(h)) in {"location", "venue"}]
    if len(headings) == 1:
        nodes = headings[0].find_next_siblings(limit=2)
        if len(nodes) == 2 and all(n.name == "p" for n in nodes):
            address, statement = map(_text, nodes)
            if (8 <= len(address) <= 120 and len(statement) <= 240 and address in child.text
                    and statement in child.text and re.search(
                        r"\b(?:courses?|lectures?|school|classes)\b.*\b(?:take place|be held) (?:on|at) "
                        r"(?:the )?.{0,75}\bcampus\b", statement, re.I)):
                return dict(location=address, mode="in-person", mode_evidence=statement)
    return {}


def supplement_heading(row: Candidate, parent: Page, child: Page, role: str, profile: dict) -> tuple[Candidate, list[str]]:
    """Match the application and teaching interval independently of a reusable home URL."""
    soup = BeautifulSoup(child.html, "html.parser")
    form = _header(child, row, soup, child=True)
    cutoff = _cutoff(parent, row)
    if (not form or form != _header(parent, row, BeautifulSoup(parent.html, "html.parser"), child=False)
            or not cutoff or urlsplit(parent.url).netloc != urlsplit(child.url).netloc
            or not any(url.rstrip("/") == parent.url.rstrip("/") and label in {"overview", "home", _words(row.title)}
                       for url, label in _links(child))
            or (_role(child.title) != role and not (role == "fees" and _words(child.title) == "information fees"))
            or any(day != row.deadline for day, _ in _all_deadlines(child.text))):
        return row, []
    quote, registration = cutoff
    if registration:
        instruction = re.search(r"\b(?:accepted|successful) applicants must (?:complete their registration|register) "
                                r"by ([A-Za-z]+ \d{1,2}, 20\d\d)\b", child.text, re.I)
        if not instruction or _safe_parse_date(instruction[1]) != registration:
            return row, []
    paragraphs = list(dict.fromkeys(_text(p) for p in soup.select("p")
                                    if not p.find(["p", "table", "h2", "h3"]) and _text(p) in child.text))
    values = {}
    if role == "fees" and soup.table:
        values = external_fee_table(child, profile)
    elif role in {"fees", "funding"}:
        # A qualification in a list or footnote cannot be dropped by joining
        # just the offer paragraphs. Reject mixed blocks rather than guessing.
        text = " ".join(paragraphs)
        if text and child.text == f"{_text(soup.h1.parent)} {text}":
            values = cost_fields(text, role, profile)
    if role != "eligibility" and not values:
        return row, []
    if "eligibility" in missing_roles(row):
        statements = [s for s in paragraphs if re.match(r"Applications are open to\b", s, re.I)]
        if len(statements) == 1:
            values.update(_eligibility(statements[0]))
    if not values:
        return row, []
    venue = _venue(soup, child)
    if venue and row.location and _words(row.location) != _words(venue["location"]):
        return row, []
    updated, fields = apply_supplement(row, child, values)
    if not fields:
        return row, []
    updated.deadline_evidence = quote
    for key in ("deadline", "duration"):
        updated.evidence_excerpts[key] = getattr(updated, key + "_evidence")
        record_origin(updated, key, parent.url)
    if venue and row.mode in {"uncertain", "in-person"}:
        updated.mode, updated.mode_evidence, updated.location = "in-person", venue["mode_evidence"], venue["location"]
        if row.mode == "uncertain":
            updated.extraction_confidence += 0.25
        for key in ("mode", "location"):
            record_origin(updated, key, child.url)
            updated.evidence_excerpts[key] = updated.mode_evidence if key == "mode" else updated.location
            fields.append(key)
    route = re.search(r"\bApplications must be submitted through the online application form\.", child.text, re.I)
    if route:
        updated.application_link = child.url
        updated.evidence_excerpts["application_link"] = route[0]
        record_origin(updated, "application_link", child.url)
        fields.append("application_link")
    return updated, fields
