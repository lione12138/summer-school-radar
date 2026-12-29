"""Document ownership and field provenance, independent of persistent programme IDs."""

from __future__ import annotations

import re
from typing import Any, Iterable
from urllib.parse import urlsplit, urlunsplit

from .models import Candidate, Page
from .urls import safe_external_url


APPLICATION_ACTION = re.compile(r"\b(?:(?:log|sign) in to apply|apply now|start your application)\b", re.I)


def document_key(url: str) -> str:
    """Match citations without interpreting opaque queries as form data.

    A bare query such as ?content/2964, repeated parameters, and a catalogue
    fragment can all identify different source material on the same path.
    """
    if not url or not url.strip():
        return ""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return ""
    tracking = {"fbclid", "gclid", "msclkid", "mc_cid", "mc_eid"}
    query = []
    for part in parts.query.split("&"):
        name = part.partition("=")[0].lower()
        if not name.startswith("utm_") and name not in tracking:
            query.append(part)
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path or "/", "&".join(query), parts.fragment))


def is_discovery_item(item: dict[str, Any]) -> bool:
    return item.get("source_layer") == "discovery" or str(item.get("source_name", "")).startswith("Discovery:")


def is_discovery_track(row: Candidate) -> bool:
    return row.source_layer == "discovery" and row.identity_key.startswith("discovery-track:")


def candidate_documents(candidate: Candidate) -> set[str]:
    urls = (candidate.source_url, candidate.application_link, *candidate.evidence_sources.values())
    return {document_key(url) for url in urls} - {""}


def document_owners(candidates: Iterable[Candidate]) -> dict[tuple[bool, str], Candidate | None]:
    """An ambiguous catalogue URL has no single owner, regardless of input order."""
    owners: dict[tuple[bool, str], Candidate | None] = {}
    for candidate in candidates:
        for document in candidate_documents(candidate):
            key = (candidate.source_layer == "discovery", document)
            owners[key] = candidate if key not in owners else None
    return owners


# Accept both the collector's field key and the evidence key in older snapshots.
_SOURCE_KEYS = {
    "deadline": ("deadline_evidence", "deadline", "deadline_status"),
    "duration": ("duration_evidence", "duration", "duration_days"),
    "fee": ("fee_evidence", "fee", "fee_eur"),
    "funding": ("funding_evidence", "funding", "funding_available", "funding_scope", "funding_type"),
    "mode": ("mode_evidence", "mode"),
}


def evidence_url(candidate: Candidate, field: str) -> str:
    field = field.removesuffix("_extract").removesuffix("_evidence")
    for key in _SOURCE_KEYS.get(field, (field,)):
        if url := candidate.evidence_sources.get(key):
            return url
    return candidate.source_url


def verified_eligibility_parts(row: Candidate, page: Page) -> tuple[str, ...]:
    """A set of independent FAQ quotations remains separate at audit time."""
    parts = tuple(row.eligibility.split("\n\n"))
    if (not 2 <= len(parts) <= 4 or page.stale_if_error or not row.programme_key
            or page.source.programme_key != row.programme_key or row.source_layer != "1"
            or page.source.layer != "1" or row.type != "summer_research_programme"
            or page.url != evidence_url(row, "eligibility") or page.url != page.source.url
            or page.source.source_id != row.registry_id
            or parts[0] != row.evidence_excerpts.get("eligibility")
            or not all(0 < len(part) <= 1000 and part in page.text for part in parts)):
        return ()
    return parts


def linked_date_sources(candidate: Candidate) -> dict[str, str]:
    """A schedule and a call joined by discovery need two fetched citations."""
    schedule = candidate.evidence_sources.get("duration")
    deadline = evidence_url(candidate, "deadline")
    if (candidate.source_layer == "discovery" and schedule and deadline
            and document_key(schedule) != document_key(deadline)):
        return {"deadline": deadline, "duration": schedule}
    return {}


def supplement_sources(candidate: Candidate) -> dict[str, str]:
    """Explicit excerpts distinguish supplements from legacy two-page citations."""
    if candidate.source_layer != "discovery":
        return {}
    primary = urlsplit(safe_external_url(candidate.source_url))
    sources = {}
    for field in ("deadline", "duration", "fee", "funding", "eligibility"):
        if field not in candidate.evidence_excerpts:
            continue
        url = safe_external_url(candidate.evidence_sources.get(field, ""))
        parts = urlsplit(url)
        # Do not fall back to the primary page on a broken or ambiguous origin.
        aliases = _SOURCE_KEYS.get(field, (field,))
        doc = document_key(url)
        if (parts.scheme != "https" or parts.netloc != primary.netloc or parts.username is not None
                or parts.port not in (None, 443)
                or any(document_key(candidate.evidence_sources.get(key, url)) != doc for key in aliases)):
            url = ""
        sources[field] = url
    return sources


def registered_attendance_quote(candidate: Candidate) -> str:
    """Only expose a registered course's literal quote from its own page."""
    text = candidate.evidence_excerpts.get("mode", "")
    if (candidate.source_layer == "1" and candidate.programme_key and text and text == candidate.mode_evidence
            and safe_external_url(candidate.source_url)
            and all(candidate.evidence_sources.get(key) == candidate.source_url for key in _SOURCE_KEYS["mode"])):
        return text
    return ""


def required_page_quotes(candidate: Candidate) -> list[tuple[str, str]]:
    """The packet builder and final verifier must require the same literal evidence."""
    dates = linked_date_sources(candidate)
    supplements = supplement_sources(candidate)
    if "deadline" in supplements or "duration" in supplements:
        # Either date may be on a third page, or both on the same Dates page.
        dates = {field: evidence_url(candidate, field) for field in ("deadline", "duration")}
    quotes = [(url, getattr(candidate, field + "_evidence")) for field, url in dates.items()]
    if attendance := registered_attendance_quote(candidate):
        quotes.append((candidate.source_url, attendance))
    quotes.extend((url, candidate.evidence_excerpts[field]) for field, url in supplements.items())
    if supplements and not is_discovery_track(candidate):
        for field in ("mode", "location", "application_link"):
            if field in candidate.evidence_excerpts:
                quotes.append((candidate.evidence_sources.get(field, ""), candidate.evidence_excerpts[field]))
    if "application_notice" in candidate.evidence_excerpts:
        quotes.append((candidate.source_url, candidate.evidence_excerpts["application_notice"]))
    if "application_overview" in candidate.evidence_excerpts:
        quotes.append((candidate.evidence_sources.get("application_overview", ""),
                       candidate.evidence_excerpts["application_overview"]))
    if candidate.source_layer == "discovery" and not is_discovery_track(candidate):
        for field in ("organizer", "application_institution", "coordinator"):
            if field in candidate.evidence_excerpts:
                quotes.append((candidate.evidence_sources.get(field, ""), candidate.evidence_excerpts[field]))
    if is_discovery_track(candidate):
        quotes.append((candidate.source_url, candidate.summary))
        for field, text in candidate.evidence_excerpts.items():
            if field not in supplements:
                quotes.append((candidate.evidence_sources.get(field, ""), text))
    return quotes


def record_origin(candidate: Candidate, field: str, url: str) -> None:
    """Replace the citation together with the accepted value, including old aliases."""
    keys = _SOURCE_KEYS.get(field, (field,))
    if field == "funding":
        candidate.evidence_excerpts.pop("funding_scope", None)
    candidate.evidence_sources = {**candidate.evidence_sources, **dict.fromkeys(keys, url)}
