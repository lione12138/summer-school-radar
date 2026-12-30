"""Join a current research-school banner to its named application routes.

No form URLs are followed. The fetched instructions are the public application
destination. Each track must have its own form and attendance and eligibility
evidence on that document.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from .application_tracks import ApplicationTrack, application_tracks
from .date_extraction import _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date
from .edition_links import _links, _usable, _words
from .evidence import record_origin
from .extract import FUNDING_PATTERNS, _deadline_status_from_text, _funding_is_offered, _target_level, extract_candidate
from .lead_recovery import _application_url, _school_name
from .models import Candidate, Page
from .programme_scope import PROGRAMME_RE
from .run_date import current_date
from .topic_taxonomy import classify_topics
from .track_scope import named_track_scope, track_key
from .utils import clean_space


_BANNER = re.compile(r"\b(?:call|applications?) (?:now )?open\s*[-–.:]?\s*closes?[: ]+"
                     r"(\d{1,2} [A-Za-z]+)(?:,? (20\d{2}))?\b", re.I)
_UNSAFE = re.compile(
    r"\b(?:online[- ]only|fully online|virtual (?:programme?|school)|hybrid|remote participation|"
    r"postponed|cancelled|canceled|sold out|registration fee|tuition fee|participation fee|"
    r"(?:travel|housing|accommodation) (?:is )?not (?:included|covered))\b", re.I,
)
_CITY = r"([A-ZÀ-ÖØ-Þ][\w'’-]*(?: [A-ZÀ-ÖØ-Þ][\w'’-]*){0,3})(?=[.,;])"
_PLACE = re.compile(r"\baccommodation in " + _CITY)
_ONSITE = re.compile(r"\b(?:in[- ]person|on[- ]site) (?:research )?(?:projects?|training|fieldwork) in " + _CITY)


def _fresh(page: Page) -> bool:
    return (page.source.layer == "discovery" and not page.stale_if_error and _usable(page.url)
            and page.url.rstrip("/") == page.source.url.rstrip("/"))


def track_target(parent: Page) -> str:
    """Charge at most one unique, explicit same-host link to the existing budget."""
    if (not _fresh(parent) or not re.search(r"\btracks?\b", parent.text, re.I)
            or not _BANNER.search(parent.text) or not PROGRAMME_RE.search(parent.title)
            or not _school_name(parent, parent.title) or not re.search(r"\bresearch\b", parent.text, re.I)):
        return ""
    targets = {url.rstrip("/"): url for url, label in _links(parent) if label == "how to apply"}
    if len(targets) != 1:
        return ""
    url = next(iter(targets.values()))
    return url if _application_url(parent.url, url) and url.rstrip("/") != parent.url.rstrip("/") else ""


def _confirmed(parent: Page, form: Page, name: str) -> tuple[ApplicationTrack, ...]:
    if (not _fresh(form) or not _fresh(parent) or not name or not parent.text.startswith(name)
            or track_target(parent).rstrip("/") != form.url.rstrip("/")
            or (_words(form.title) != "how to apply" and not form.text.startswith("How to Apply "))):
        return ()
    labels = {_words(name), _words(parent.title), _words(urlsplit(parent.url).path.strip("/").split("/")[-1])}
    back = {url.rstrip("/") for url, label in _links(form) if label and label in labels}
    if back != {parent.url.rstrip("/")} or _date_ranges(parent.text):
        return ()
    banners = list(_BANNER.finditer(parent.text))
    tracks = application_tracks(form, name)
    if len(banners) != 1 or not tracks:
        return ()
    first = tracks[0]
    banner = banners[0]
    if (first.deadline != _safe_parse_date(f"{banner[1]} {banner[2] or first.deadline.year}")
            or first.opening_date and first.opening_date > current_date()
            or first.deadline.year not in {first.start_date.year, first.start_date.year - 1}
            or any(day != first.deadline for day, _ in _all_deadlines(parent.text))
            or any(t.start_date <= current_date() for t in tracks)):
        return ()
    for p in (parent, form):
        if (_UNSAFE.search(p.text) or _jsonld_events(p.html)
                or _deadline_status_from_text(p.text, first.deadline) != "open"
                or any(int(year) != first.start_date.year for year in re.findall(r"20\d\d", urlsplit(p.url).path))):
            return ()
    return tracks


def _common(parent: Page, name: str, tracks: tuple[ApplicationTrack, ...], profile: dict) -> Candidate | None:
    """Accept shared facts only from explicit whole-cohort statements."""
    soup = BeautifulSoup(parent.html, "html.parser")
    paragraphs = []
    for node in soup.select("p"):
        text = clean_space(node.get_text(" "))
        if not 25 <= len(text) <= 1000 or text not in parent.text:
            continue
        if node.has_attr("hidden") or node.find_parent(hidden=True) or node.find_parent(attrs={"aria-hidden": "true"}):
            continue
        heading = node.find_previous(["h1", "h2", "h3", "h4", "h5", "h6"])
        context = _words(heading.get_text(" ") if heading else "")
        if (re.search(r"\b(?:only|except|limited|restricted|conditional|tracks?)\b", context)
                or any(_words(t.name) in context or _words(t.name) in _words(text) for t in tracks)):
            continue
        paragraphs.append(text)

    def unique(pattern):
        choices = [s for s in paragraphs if re.search(pattern, s, re.I)]
        return choices[0] if len(choices) == 1 else ""

    intro = unique(rf"\b{re.escape(name)} (?:is a collaboration|is (?:hosted|organised|organized) by)")
    project = unique(r"\b(?:each|every|all) (?:selected )?(?:fellows?|participants?|students?)\b.{0,140}"
                     r"\b(?:faculty|in[- ]person|on[- ]site)\b")
    benefits = unique(r"\b(?:every|each|all) (?:selected|admitted) (?:fellows?|participants?|students?) "
                      r"(?:receives?|will receive)\b")
    residence = _PLACE.search(benefits)
    venue = _ONSITE.search(project)
    lab = (re.search(r"\blab(?:oratory)?\b", project, re.I)
           and re.search(r"\b(?:experiments|laboratory work|lab work)\b", project, re.I))
    if (not intro or not (venue or lab and residence)
            or venue and residence and venue[1] != residence[1]
            or re.search(r"\b(?:only|except|unless|may|might|limited|competitive|depending|subject to|tracks?)\b",
                         benefits + " " + project, re.I)):
        return None
    base = extract_candidate(parent, profile, allow_undated_discovery=True)
    support = [label for label, pattern in FUNDING_PATTERNS.items() if _funding_is_offered(benefits, pattern)]
    if (not base or base.sessions or base.source_conflicts or base.is_online_only or base.fee_eur is not None
            or base.fee or base.flexible_research_dates or bool(benefits) != bool(support)
            or not support and base.funding_available is not None):
        return None
    # The advertised number of weeks can describe just the standard route.
    # The lab project and common benefits do not contain a course calendar.
    if any(_date_ranges(s) or re.search(r"\b\d+[- ](?:days?|weeks?|months?)\b", s, re.I)
           for s in (intro, project, benefits)):
        return None
    organizer = base.organizer or re.sub(r"\s+(?:Summer|Winter|Spring|Autumn) School(?: 20\d\d)?$", "", name)
    excerpts = {"organizer": intro}
    if benefits:
        excerpts["funding"] = benefits
    return replace(base, title=name, summary=project, mode="in-person", mode_evidence=project,
                   location=(venue or residence)[1], organizer=organizer, funding_type=support,
                   funding_available=True if support else None, funding_evidence=benefits, funding_scope="",
                   discovery_verified=False, extraction_confidence=1.0 if support else 0.75,
                   evidence_sources={}, evidence_excerpts=excerpts)


def _route(base: Candidate, form: Page, track: ApplicationTrack, profile: dict) -> Candidate:
    name = re.sub(r" 20\d{2}$", "", base.title)
    year = track.start_date.year
    title = f"{name} {year} – {track.name}"
    key = track_key(base.source_url, name, track.name)
    quotes = dict(base.evidence_excerpts, track_heading=track.heading, application_instructions=track.instructions,
                  deadline=track.deadline_evidence, duration=track.duration_evidence,
                  eligibility=track.eligibility_evidence[0], application_link=track.application_evidence)
    for index, text in enumerate(track.eligibility_evidence[1:], 2):
        quotes[f"eligibility_{index}"] = text
    if track.opening_evidence:
        quotes["opening_evidence"] = track.opening_evidence
    # Use the shared description of the work, never the subjects mentioned
    # under another route or in lists of ineligible degrees.
    intro = form.text[:form.text.index(track.deadline_evidence)]
    topics = classify_topics(title, intro + " " + base.summary, profile.get("preferred_topics", []))
    level = _target_level(intro)
    if re.search(r"\bundergraduates?\b", intro, re.I):
        level = "Undergraduate" + (f", {level}" if level != "uncertain" else "")
    row = replace(
        base, title=title, identity_key=f"discovery-track:{key}:{year}", programme_key=f"track:{key}",
        start_date=track.start_date, end_date=track.end_date, duration_evidence=track.duration_evidence,
        duration_days=(track.end_date - track.start_date).days + 1, deadline=track.deadline,
        deadline_status="open", deadline_evidence=track.deadline_evidence, application_link=form.url,
        application_opens=track.opening_date, opening_evidence=track.opening_evidence,
        eligibility=track.eligibility, target_level=level, evidence_excerpts=quotes, evidence_sources={},
        primary_topics=topics.primary, secondary_topics=topics.secondary, topic_evidence=topics.evidence,
        topic_keywords=topics.primary + topics.secondary,
    )
    for field in ("organizer", "summary", "mode", "location", "funding"):
        record_origin(row, field, base.source_url)
    for field in ("start_date", "end_date", "deadline", "duration", "eligibility", "track_heading",
                  "target_level", "application_link", "application_instructions",
                  "application_opens", "opening_evidence", *(k for k in quotes if k.startswith("eligibility_"))):
        record_origin(row, field, form.url)
    return row


def split_tracks(parent: Page, form: Page, profile: dict) -> list[Candidate]:
    name = _school_name(parent, parent.title)
    tracks = _confirmed(parent, form, name)
    if not tracks or not (base := _common(parent, name, tracks, profile)):
        return []
    scopes = named_track_scope(parent, form, tracks)
    rows = []
    for track in tracks:
        row = _route(base, form, track, profile)
        if track.name in scopes:
            row.evidence_excerpts["track_scope"] = scopes[track.name]
            record_origin(row, "track_scope", form.url)
        rows.append(row)
    return rows


def track_windows(row: Candidate, pages: Sequence[Page], width: int) -> list[tuple[str, str]]:
    """Reconstruct ownership before citing either shared document in an audit."""
    parents = [p for p in pages if p.url == row.source_url and _fresh(p)]
    forms = [p for p in pages if p.url == row.application_link and _fresh(p)]
    if len(parents) != 1 or len(forms) != 1:
        return []
    parent, form = parents[0], forms[0]
    expected = next((r for r in split_tracks(parent, form, {}) if r.identity_key == row.identity_key), None)
    fields = ("title", "start_date", "end_date", "deadline", "application_opens", "duration_days",
              "eligibility", "evidence_sources", "evidence_excerpts", "summary", "mode", "location",
              "organizer", "target_level", "funding_evidence", "funding_available", "funding_type", "funding_scope",
              "fee", "fee_eur", "duration_evidence", "deadline_evidence")
    if not expected or any(getattr(expected, key) != getattr(row, key) for key in fields):
        return []
    quotes = row.evidence_excerpts
    # Include the shared call year and opening time with the common deadline.
    end = form.text.index(row.deadline_evidence) + len(row.deadline_evidence)
    call = re.search(r"\b20\d{2} (?:application )?call\b", form.text[:end], re.I)
    if not call:
        return []
    windows = [(parent.url, quotes["organizer"]), (parent.url, row.summary)]
    if row.funding_evidence:
        windows.append((parent.url, row.funding_evidence))
    windows.extend([(form.url, form.text[max(0, min(call.start(), end - width)):end]),
                    (form.url, row.duration_evidence), (form.url, quotes["application_instructions"])])
    # Adjacent eligibility clauses can share a literal window. Search only
    # after the verified heading, since two routes can repeat a sentence.
    start = form.text.index(quotes["track_heading"])
    offset = start + len(quotes["track_heading"])
    for field in sorted((k for k in quotes if k.startswith("eligibility")), key=lambda k: (len(k), k)):
        text = quotes[field]
        pos = form.text.find(text, offset)
        if pos < 0:
            return []
        if pos + len(text) - start > width or "If your country is not on this list" in form.text[offset:pos]:
            windows.append((form.url, form.text[start:offset]))
            start = pos
        offset = pos + len(text)
    windows.append((form.url, form.text[start:offset]))
    if "track_scope" in quotes:
        windows.append((form.url, quotes["track_scope"]))
    if any(not text or text not in (parent.text if url == parent.url else form.text) for url, text in windows):
        return []
    return windows
