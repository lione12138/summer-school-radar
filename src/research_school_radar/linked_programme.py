"""Complete a search result from reciprocal, edition-specific official documents.

Confirm the edition from a dated programme path or matching dated headers.
Similar text, a shared hostname or a search title cannot authorize a join.
Never feed a supplemental page back into link discovery.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
import re
from itertools import zip_longest
from time import sleep

import requests
from bs4 import BeautifulSoup

from .application_tracks import has_track_sections
from .date_extraction import _date_ranges
from .discovery_input import fetch_discovery_page
from .discovery_filter import discovery_url_key
from .discovery_pdf import fetch_pdf_notice, pdf_target, supplement_pdf
from .edition_links import (
    _YEAR, _edition, _peer, _teaching_dates_agree, _unambiguous, _words,
    child_targets, confirmed_child,
)
from .evidence import evidence_url, record_origin
from .extract import extract_candidate
from .linked_application import application_target, connect_application
from .edition_portal import application_path, confirm_portal, portal_notice
from .linked_fields import APPLICATION_ROUTE, _conflict, missing_roles, supplement, supplement_call, teaching_only
from .linked_heading import heading_targets, supplement_heading
from .linked_tracks import split_tracks, track_target
from .models import Candidate, Page, Source
from .run_date import current_date
from .university_call import confirm_university_call, university_referral
from .utils import clean_space


@dataclass
class Completion:
    candidates: list[Candidate]
    evidence: list[Page] = field(default_factory=list)
    attempt_log: list[str] = field(default_factory=list)
    outcomes: list[dict] = field(default_factory=list)
    scoped_urls: set[str] = field(default_factory=set)

    @property
    def attempted(self) -> set[str]:
        """Distinct destinations. Use the full log to charge the shared budget."""
        return set(self.attempt_log)


def _incomplete(row: Candidate) -> bool:
    if (row.source_layer != "discovery" or row.source_conflicts or row.sessions or row.flexible_research_dates
            or row.deadline_status in {"closed", "not_open"} or row.is_online_only):
        return False
    return bool(
        (row.deadline and row.deadline >= current_date() and not (row.start_date or row.end_date or row.duration_days))
        or (not row.deadline and row.start_date and row.start_date > current_date() and row.end_date)
    )


def _overview_summary(page: Page, fallback: str) -> str:
    """Prefer a self-contained descriptive block to a flattened list of links."""
    soup = BeautifulSoup(page.html, "html.parser")
    for block in soup.select("p,div"):
        if block.find(["div", "p", "a", "nav", "ul", "button"]):
            continue
        text = clean_space(block.get_text(" "))
        # A quoted heading followed by a full explanatory sentence is a
        # common consequence of flattening a heading and a line break.
        lead = re.match(r'^(?:"[^"]{5,120}"|“[^”]{5,120}”) (?=The (?:central )?theme\b)', text)
        if lead:
            text = text[lead.end():]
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


def _temporary_failure(exc: Exception) -> bool:
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        return (exc.response.status_code in {408, 502, 503, 504}
                and "Retry-After" not in exc.response.headers)
    if isinstance(exc, (requests.exceptions.SSLError, requests.exceptions.ProxyError)):
        return False
    return isinstance(exc, (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError))


class _Documents:
    """Reuse input documents and share one attempt counter across every link type."""

    def __init__(self, pages: list[Page], result: Completion, limit: int, recheck_urls: set[str], unavailable=()):
        self.result = result
        self.unavailable = unavailable
        self.available = {p.url.rstrip("/"): p for p in pages}
        self.seen = {url.rstrip("/") for p in pages for url in (p.url, p.source.url)}
        self.limit = limit
        self.rechecks = recheck_urls

    def _fetch(self, owner: str, url: str, trace: dict) -> Page | None:
        # A recheck can spend one more slot on the same exact path. Always
        # repeat DNS and redirect checks and never fall back to old evidence.
        for attempt in range(2):
            self.result.attempt_log.append(url)
            try:
                return fetch_discovery_page(Source("", url, "discovery", "", "search_result"), exact_path=True)
            except Exception as exc:  # Optional requests cannot abort the scan.
                error = type(exc).__name__
                if isinstance(exc, requests.HTTPError) and exc.response is not None:
                    error = f"HTTP {exc.response.status_code}"
                trace.setdefault("attempt_errors", []).append(error)
                if (attempt or owner not in self.rechecks or len(self.result.attempt_log) >= self.limit
                        or not _temporary_failure(exc)):
                    break
                sleep(1)
        trace["outcome"] = "fetch_failed"
        return None

    def obtain(self, owner: str, url: str, role: str = "") -> tuple[Page | None, dict]:
        key = url.rstrip("/")
        peer = self.available.get(key)
        trace = {"url": owner, "evidence_url": url, "reused": bool(peer), "outcome": "unconfirmed"}
        if role:
            trace["role"] = role
        self.result.outcomes.append(trace)
        if peer is None:
            if discovery_url_key(url) in self.unavailable:
                trace["outcome"] = "registry_unavailable"
                return None, trace
            if key in self.seen or len(self.result.attempt_log) >= self.limit:
                trace["outcome"] = "already_attempted" if key in self.seen else "budget"
                return None, trace
            self.seen.add(key)
            peer = self._fetch(owner, url, trace)
            if peer is None:
                return None, trace
        if peer.url.rstrip("/") != key or peer.source.url.rstrip("/") != key:
            return None, trace
        return peer, trace

    def obtain_pdf(self, parent: Page, url: str) -> tuple[list[Page], dict]:
        trace = {"url": parent.url, "evidence_url": url, "reused": False, "role": "pdf"}
        self.result.outcomes.append(trace)
        if discovery_url_key(url) in self.unavailable:
            trace["outcome"] = "registry_unavailable"
            return [], trace
        if url in self.seen or len(self.result.attempt_log) >= self.limit:
            trace["outcome"] = "already_attempted" if url in self.seen else "budget"
            return [], trace
        self.seen.add(url)
        self.result.attempt_log.append(url)
        try:
            return fetch_pdf_notice(parent, url), trace
        except Exception as exc:
            trace.update(outcome="fetch_failed", attempt_errors=[type(exc).__name__])
            return [], trace


def _eligible(row: Candidate) -> bool:
    return (row.source_layer == "discovery" and not row.source_conflicts and not row.sessions
            and not row.flexible_research_dates and not row.is_online_only
            and row.deadline_status not in {"closed", "not_open"}
            and (not row.deadline or row.deadline >= current_date())
            and (not row.start_date or row.start_date > current_date()))


def _plan(row: Candidate, targets: dict[str, str]):
    missing = missing_roles(row)
    needs_faq = bool(targets.get("faq") and missing.difference(targets))
    needs_pdf = bool(targets.get("pdf") and missing.difference(targets))
    if "dates" in missing:
        if targets.get("dates"):
            yield "dates"
            if targets.get("application"):
                yield "application"
        elif "dates" not in targets and needs_faq:
            yield "faq"
            needs_faq = False
        elif "dates" not in targets and needs_pdf:
            yield "pdf"
            needs_pdf = False
        else:
            return
    for role in ("fees", "funding", "eligibility"):
        if role in missing and targets.get(role):
            yield role
    if needs_faq:
        yield "faq"
    if needs_pdf:
        yield "pdf"


def _supplements(docs: _Documents, profile: dict) -> None:
    result = docs.result
    original_count = len(result.candidates)
    sources = {row.source_url.rstrip("/") for row in result.candidates}
    plans = []
    shared_headers = set()
    # Only original search results may initiate another request. A fetched
    # overview may supply facts to an application, never lead to a second hop.
    for key, page in docs.available.items():
        if (key in sources or page.url in result.scoped_urls
                or page.source.layer != "discovery" or not _edition(page.title, page.url)
                or not APPLICATION_ROUTE.search(page.text)
                or not (child_targets(page).get("dates") or pdf_target(page))):
            continue
        provisional = extract_candidate(page, profile, allow_undated_discovery=True)
        if provisional and not (provisional.start_date or provisional.deadline):
            result.candidates.append(provisional)
    for index, row in enumerate(result.candidates):
        parent = docs.available.get(evidence_url(row, "title").rstrip("/"))
        if not parent or not _eligible(row):
            continue
        targets = heading_targets(parent, row)
        if targets:
            shared_headers.add(index)
        elif _words(row.title) == _words(parent.title):
            targets = child_targets(parent)
            if index >= original_count and targets.get("dates") and (call := _peer(parent)):
                targets["application"] = call
            if notice := pdf_target(parent):
                targets["pdf"] = notice
        plans.append([(index, parent, targets, role) for role in _plan(row, targets)])
    used = set()
    notices = {}
    schedules = {}
    # Each eligible programme gets a first turn before any gets a second turn.
    for batch in zip_longest(*plans):
        for task in batch:
            if task is None:
                continue
            index, parent, targets, role = task
            row = result.candidates[index]
            missing = missing_roles(row)
            allowed = missing.difference(targets) if role in {"faq", "pdf"} else missing & {role}
            if role == "application":
                if index not in schedules:
                    continue
                allowed = {"dates"}
            if not allowed or row.source_conflicts or "dates" in missing and "dates" not in allowed:
                continue
            if role == "pdf":
                documents, trace = docs.obtain_pdf(parent, targets[role])
                if not documents:
                    continue
                updated, fields = supplement_pdf(row, parent, documents, allowed, profile)
                if fields:
                    notices[index] = documents
            else:
                child, trace = docs.obtain(row.source_url, targets[role], role)
                if not child:
                    continue
                documents = [child]
                if index in shared_headers:
                    updated, fields = supplement_heading(row, parent, child, role, profile)
                elif confirmed_child(parent, child, role):
                    year = int(_YEAR.search(_words(parent.title))[0])
                    if role == "dates" and "application" in targets and teaching_only(row, child, year):
                        schedules[index] = child, trace
                        trace["outcome"] = "missing_application"
                        continue
                    if role == "application":
                        calendar, schedule_trace = schedules[index]
                        documents.append(calendar)
                        updated, fields = supplement_call(row, parent, calendar, child, profile, year)
                    else:
                        updated, fields = supplement(row, parent, child, role, allowed, profile, year)
                else:
                    continue
                if fields and index in notices:
                    updated, _ = supplement_pdf(updated, parent, notices[index], set(), profile)
            if updated.source_conflicts:
                result.candidates[index] = updated
                trace["outcome"] = "conflict"
            elif not fields:
                trace["outcome"] = "no_supported_fields"
            elif all(_teaching_dates_agree(p, updated.start_date, updated.end_date) for p in (parent, *documents)):
                result.candidates[index] = updated
                trace.update(outcome="completed", fields=fields)
                if role == "application":
                    schedule_trace.update(outcome="completed", fields=["duration"])
                used.update(p.url.rstrip("/") for p in documents)
                result.scoped_urls.update(p.url for p in documents)
                result.evidence.extend(documents)
    result.candidates = [
        row for i, row in enumerate(result.candidates)
        if row.source_url.rstrip("/") not in used
        and (i < original_count or row.start_date and row.end_date and row.deadline)
    ]


def _named_routes(docs: _Documents, profile: dict) -> None:
    """Undated parents have no ordinary row. Do not use a generic first range."""
    result = docs.result
    pages = [p for p in docs.available.values() if p.source.layer == "discovery"]
    for page in pages:
        if has_track_sections(page):
            result.scoped_urls.add(page.url)
    for parent in sorted(pages, key=lambda p: p.url not in docs.rechecks):
        if parent.url in result.scoped_urls or not (url := track_target(parent)):
            continue
        result.scoped_urls.add(parent.url)
        form, trace = docs.obtain(parent.url, url, "application_tracks")
        if form is None or form.source.layer != "discovery":
            continue
        result.scoped_urls.add(form.url)
        rows = split_tracks(parent, form, profile)
        if not rows:
            trace["outcome"] = "unconfirmed_tracks"
            continue
        result.evidence.append(form)
        result.candidates.extend(rows)
        trace.update(outcome="completed", tracks=len(rows),
                     fields=["duration", "deadline", "eligibility", "application_link"])


def _application_routes(docs: _Documents) -> None:
    """Only spend the remaining common budget. Never treat a form as a new lead."""
    result = docs.result
    catalogues = set()
    for index, row in enumerate(result.candidates):
        if not _eligible(row) or row.source_url in result.scoped_urls:
            continue
        parent = docs.available.get(row.source_url.rstrip("/"))
        if parent and (referral := university_referral(parent, row)):
            result.candidates[index] = _conflict(row, parent, "Unverified university application route")
            if not referral.url:
                continue
            course, trace = docs.obtain(row.source_url, referral.url, "application_route")
            if course and (updated := confirm_university_call(row, parent, referral, course)):
                result.candidates[index] = updated
                result.evidence.append(course)
                result.scoped_urls.add(course.url)
                catalogues.add(course.url.rstrip("/"))
                fields = ["location", "application_institution", "application_overview", "application_link"]
                if "coordinator" in updated.evidence_excerpts:
                    fields.append("coordinator")
                trace.update(outcome="completed", fields=fields)
            continue
        if parent and (portal := portal_notice(parent, row)):
            url, notice = portal
            result.candidates[index] = _conflict(row, parent, "Unverified application website")
            if not url:
                continue
            home, trace = docs.obtain(row.source_url, url, "edition_website")
            if not home or not (path := application_path(home, row)):
                continue
            form, route = docs.obtain(row.source_url, path, "application_route")
            if form and (updated := confirm_portal(row, notice, home, form)):
                result.candidates[index] = updated
                result.evidence.extend([home, form])
                result.scoped_urls.update([home.url, form.url])
                trace.update(outcome="completed", fields=["application_overview"])
                route.update(outcome="completed", fields=["application_link"])
            continue
        if not parent or not (target := application_target(parent, row)):
            continue
        if not target.url:
            result.candidates[index] = _conflict(row, parent, "Unresolved application placeholder")
            continue
        child, trace = docs.obtain(row.source_url, target.url, "application_route")
        updated = connect_application(row, parent, target, child) if child else row
        if updated is row:
            # A failed or budget-limited check cannot make the old news
            # article (or a template placeholder) an application route.
            result.candidates[index] = _conflict(row, parent, "Unverified application route")
            continue
        result.candidates[index] = updated
        result.evidence.append(child)
        if updated.source_conflicts:
            trace["outcome"] = "conflict"
        else:
            trace.update(outcome="completed", fields=["application_link"])
            result.scoped_urls.add(child.url)
    # A catalogue page can also arrive independently in organic results.
    # Only consume the unstructured duplicate after a successful pairing.
    if catalogues:
        result.candidates = [
            row for row in result.candidates
            if row.source_layer != "discovery" or row.identity_key or row.source_url.rstrip("/") not in catalogues
        ]


def complete_editions(pages: list[Page], candidates: list[Candidate], profile: dict, *, limit: int = 4,
                      recheck_urls: set[str] | None = None, unavailable=()) -> Completion:
    """Pair instructions with the overview, then fill gaps from scoped child pages."""
    result = Completion([])
    docs = _Documents(pages, result, limit, recheck_urls or set(), unavailable)
    _named_routes(docs, profile)
    consumed = {url.rstrip("/") for url in result.scoped_urls}
    # Preserve search order within both groups. Rechecks are otherwise
    # appended last by the scanner and can starve behind new leads.
    for row in sorted(candidates, key=lambda row: row.source_url not in docs.rechecks):
        source = row.source_url.rstrip("/")
        if source in consumed:
            continue
        result.candidates.append(row)
        page = docs.available.get(source)
        if not page or not _incomplete(row) or not _unambiguous(page) or not (url := _peer(page)):
            continue
        key = url.rstrip("/")
        if key in consumed:
            continue
        peer, trace = docs.obtain(page.url, url)
        if not peer or _peer(peer).rstrip("/") != source or not _unambiguous(peer):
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
    _supplements(docs, profile)
    _application_routes(docs)
    return result
