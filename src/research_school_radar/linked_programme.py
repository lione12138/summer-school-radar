"""Join a dated discovery overview and its own application instructions.

The public site is not a source registry. A dated programme path, visible
name, reciprocal links and two independently extracted documents are all
required. Similar text, a shared hostname or a search title cannot authorize
a join. Never feed a supplemental page back into link discovery.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .date_extraction import _all_deadlines, _date_ranges, _jsonld_events
from .discovery_input import fetch_discovery_page
from .evidence import record_origin
from .extract import extract_candidate
from .models import Candidate, Page, Source
from .programme_scope import PROGRAMME_RE
from .run_date import current_date
from .urls import safe_external_url
from .utils import clean_space


@dataclass
class Completion:
    candidates: list[Candidate]
    evidence: list[Page] = field(default_factory=list)
    attempted: set[str] = field(default_factory=set)
    outcomes: list[dict] = field(default_factory=list)


_APPLICATION = re.compile(
    r"(?:apply|applications?|registration|how to apply)"
    r"(?: (?:costs?|fees?|terms|of|and|conditions|registration|information|instructions|process))*"
)
_YEAR = re.compile(r"\b20\d{2}\b")
_AMBIGUOUS = re.compile(r"\b(?:two|multiple|both|different|separate)\s+(?:tracks|sessions|cohorts)\b", re.I)


def _words(value: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", value.casefold()))


def _usable(url: str) -> bool:
    if not safe_external_url(url):
        return False
    parts = urlsplit(url)
    return (parts.scheme == "https" and not parts.query and not parts.fragment
            and not parts.username and not parts.password and parts.port in (None, 443)
            and not re.search(r"[%\\]|//|(?:^|/)\.{1,2}(?:/|$)", parts.path))


def _edition(title: str, url: str) -> bool:
    name = _words(title)
    slug = _words(urlsplit(url).path.rstrip("/").split("/")[-1])
    # A bare "Summer School 2027" is not a distinctive name.
    remainder = _YEAR.sub("", PROGRAMME_RE.sub("", name))
    return (name == slug and len(_YEAR.findall(name)) == 1 and bool(PROGRAMME_RE.search(name))
            and bool(set(re.findall(r"[a-z]{2,}", remainder)) - {"the", "international", "annual"}))


def _links(page: Page):
    soup = BeautifulSoup(page.html, "html.parser")
    for a in soup.select("a[href]"):
        if a.find_parent(["header", "footer", "script", "template"]) or a.find_parent(hidden=True):
            continue
        try:
            target = urljoin(page.url, a["href"])
        except ValueError:
            continue
        if _usable(target) and urlsplit(target).netloc == urlsplit(page.url).netloc:
            yield target, _words(a.get_text(" ", strip=True))


def _peer(page: Page) -> str:
    """Only a direct named parent and a single labelled application child."""
    if page.stale_if_error or page.source.layer != "discovery" or not _usable(page.url):
        return ""
    root = page.url.rstrip("/") + "/"
    targets = {}
    if _edition(page.title, page.url):
        for url, label in _links(page):
            if (url.startswith(root) and _APPLICATION.fullmatch(_words(url[len(root):]))
                    and _APPLICATION.fullmatch(label)):
                targets[url.rstrip("/")] = url
    elif _APPLICATION.fullmatch(_words(page.title)):
        for url, label in _links(page):
            prefix = url.rstrip("/") + "/"
            if (root.startswith(prefix) and _APPLICATION.fullmatch(_words(root[len(prefix):]))
                    and _edition(label, url)):
                targets[url.rstrip("/")] = url
    return next(iter(targets.values())) if len(targets) == 1 else ""


def _incomplete(row: Candidate) -> bool:
    if (row.source_layer != "discovery" or row.source_conflicts or row.sessions or row.flexible_research_dates
            or row.deadline_status in {"closed", "not_open"} or row.is_online_only):
        return False
    return bool(
        (row.deadline and row.deadline >= current_date() and not (row.start_date or row.end_date or row.duration_days))
        or (not row.deadline and row.start_date and row.start_date > current_date() and row.end_date)
    )


def _unambiguous(page: Page) -> bool:
    if (_AMBIGUOUS.search(page.text) or len(_jsonld_events(page.html)) > 1
            or len(_date_ranges(page.text)) > 1 or len(_all_deadlines(page.text)) > 1):
        return False
    # Dates in application prose can belong to the previous calendar year.
    # A different edition in a programme/call heading is a contradiction.
    years = _YEAR.findall(_words(urlsplit(page.url).path))
    if len(years) != 1:
        return False
    soup = BeautifulSoup(page.html, "html.parser")
    for heading in soup.select("h1,h2,h3,h4"):
        text = clean_space(heading.get_text(" "))
        if text not in page.text or not (PROGRAMME_RE.search(text) or "application" in text.casefold()):
            continue
        if any(year != years[0] for year in _YEAR.findall(text)):
            return False
        if (PROGRAMME_RE.search(text) and _YEAR.search(text)
                and _words(text) not in _words(urlsplit(page.url).path)):
            return False
    return True


def _teaching_dates_agree(page: Page, start, end) -> bool:
    """A labelled sidebar date can veto a join, never authorize one."""
    soup = BeautifulSoup(page.html, "html.parser")
    for label in soup.select("strong,dt,th"):
        name = clean_space(label.get_text(" ")).rstrip(":")
        if not re.fullmatch(r"(?:(?:summer|winter|spring|autumn|training) school|course|program(?:me)?)(?: dates)?", name, re.I):
            continue
        if label.find_parent(["header", "footer", "nav"]):
            continue
        # Only the next nonempty text node may belong to this label.
        value = next((s for s in label.next_elements
                      if isinstance(s, str) and s.strip() and label not in s.parents), "")
        for first, last, _ in _date_ranges(clean_space(value or "")[:64]):
            if (first, last) != (start, end):
                return False
    return True


def _overview_summary(page: Page, fallback: str) -> str:
    """Prefer a self-contained descriptive block to a flattened list of links."""
    soup = BeautifulSoup(page.html, "html.parser")
    for block in soup.select("p,div"):
        if block.find(["div", "p", "a", "nav", "ul", "button"]):
            continue
        text = clean_space(block.get_text(" "))
        if (90 <= len(text) <= 650 and text in page.text and text.endswith(".")
                and re.search(r"\b(?:research|participants|course|school|training)\b", text, re.I)):
            return text
    return fallback


def _join(overview: Page, course: Candidate, instructions: Page, form: Candidate, source_url: str) -> Candidate | None:
    ranges = _date_ranges(overview.text)
    if not (course.start_date and course.end_date and form.deadline and len(ranges) == 1
            and ranges[0][:2] == (course.start_date, course.end_date)
            and course.start_date.year == course.end_date.year == int(_YEAR.search(_words(overview.title))[0])
            and form.deadline <= course.start_date and form.deadline_status == "open"
            and form.deadline_evidence and form.deadline_evidence in instructions.text):
        return None
    if (course.deadline or form.start_date or form.end_date or course.sessions or form.sessions
            or course.source_conflicts or form.source_conflicts or course.is_online_only or form.is_online_only):
        return None
    if not all(_teaching_dates_agree(p, course.start_date, course.end_date) for p in (overview, instructions)):
        return None
    if (course.organizer and form.organizer and _words(course.organizer) != _words(form.organizer)
            or course.location and form.location and _words(course.location) != _words(form.location)
            or course.mode != "uncertain" and form.mode != "uncertain" and course.mode != form.mode
            or course.fee_eur is not None and course.fee_eur != form.fee_eur
            or course.funding_available is not None and course.funding_available != form.funding_available):
        return None
    # The application remains authoritative for deadline, fee, support and
    # eligibility. The overview supplies only identity, venue and teaching dates.
    joined = replace(form, source_url=source_url, application_link=instructions.url,
                     title=overview.title, start_date=course.start_date, end_date=course.end_date,
                     duration_days=(course.end_date - course.start_date).days + 1,
                     duration_evidence=ranges[0][2], discovery_verified=False,
                     evidence_sources={}, evidence_excerpts=dict(form.evidence_excerpts))
    for key in ("deadline", "fee", "eligibility", "application_link", "target_level", "summary",
                "application_opens", "opening_evidence", "funding_evidence", "funding_type", "funding_available",
                "funding_scope", "organizer", "location", "mode"):
        record_origin(joined, key, instructions.url)
    for key in ("title", "start_date", "end_date", "duration"):
        record_origin(joined, key, overview.url)
    for key in ("organizer", "location", "summary"):
        if value := getattr(course, key):
            setattr(joined, key, value)
            record_origin(joined, key, overview.url)
    if course.mode != "uncertain":
        joined.mode, joined.mode_evidence = course.mode, course.mode_evidence
        record_origin(joined, "mode", overview.url)
    if course.organizer:
        host = re.escape(course.organizer)
        # A named host is not necessarily the sole organizer. Retain its role
        # if the call identifies the local organizing team at that institution.
        if (re.search(r"\bhosted by (?:the )?" + host + r"\b", overview.text, re.I)
                and re.search(r"\blocal organi[sz]ers at (?:the )?" + host + r"\b", instructions.text, re.I)):
            joined.organizer = f"{course.organizer} (local host)"
        # A host address alone is not an attendance requirement.
        at_campus = re.search(r"\b(?:take place|be held) at (?:the )?[^.;]{0,50}\bcampus of " + host + r"\b",
                              overview.text, re.I)
        if at_campus and not joined.location:
            place = re.search(host + r", [A-ZÀ-ÖØ-Þ][\w-]*(?: [A-ZÀ-ÖØ-Þ][\w-]*){0,2}(?=\s+\d|[.;])", overview.text)
            joined.location = place[0] if place else course.organizer
            record_origin(joined, "location", overview.url)
    if course.summary:
        joined.summary = _overview_summary(overview, course.summary)
    # Both date fields are known, the other two signals remain independent.
    financial = joined.fee_eur is not None or joined.funding_available is True
    joined.extraction_confidence = (2 + (joined.mode != "uncertain") + financial) / 4
    return joined


def complete_editions(pages: list[Page], candidates: list[Candidate], profile: dict, *, limit: int = 4) -> Completion:
    """Use existing pages before spending a shared one-hop attempt, even on errors."""
    result = Completion([])
    available = {p.url.rstrip("/"): p for p in pages}
    seen = {url.rstrip("/") for p in pages for url in (p.url, p.source.url)}
    consumed = set()
    for row in candidates:
        source = row.source_url.rstrip("/")
        if source in consumed:
            continue
        result.candidates.append(row)
        page = available.get(source)
        if not page or not _incomplete(row) or not _unambiguous(page) or not (url := _peer(page)):
            continue
        key = url.rstrip("/")
        if key in consumed:
            continue
        peer = available.get(key)
        trace = {"url": page.url, "evidence_url": url, "reused": bool(peer), "outcome": "unconfirmed"}
        result.outcomes.append(trace)
        if peer is None:
            if key in seen or len(result.attempted) >= limit:
                trace["outcome"] = "already_attempted" if key in seen else "budget"
                continue
            result.attempted.add(url)
            seen.add(key)
            try:
                peer = fetch_discovery_page(Source("", url, "discovery", "", "search_result"), exact_path=True)
            except Exception:  # Optional evidence can never abort a scan.
                trace["outcome"] = "fetch_failed"
                continue
        if (peer.url.rstrip("/") != key or _peer(peer).rstrip("/") != source or not _unambiguous(peer)):
            continue
        other = extract_candidate(peer, profile)
        if other is None or not _incomplete(other):
            continue
        pair = (page, row, peer, other) if _edition(page.title, page.url) else (peer, other, page, row)
        joined = _join(*pair, page.url)
        if joined is not None:
            result.candidates[-1] = joined
            result.evidence.append(peer)
            consumed.update((key, source))
            trace["outcome"] = "completed"
    return result
