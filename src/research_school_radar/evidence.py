"""Document ownership and field provenance, independent of persistent programme IDs."""

from __future__ import annotations

from typing import Any, Iterable
from urllib.parse import urlsplit, urlunsplit

from .models import Candidate


def document_key(url: str) -> str:
    """Match citations without interpreting opaque queries as form data.

    A bare query such as ?content/2964, repeated parameters, and a catalogue
    fragment can all identify different source material on the same path.
    """
    if not url or not url.strip():
        return ""
    parts = urlsplit(url.strip())
    tracking = {"fbclid", "gclid", "msclkid", "mc_cid", "mc_eid"}
    query = []
    for part in parts.query.split("&"):
        name = part.partition("=")[0].lower()
        if not name.startswith("utm_") and name not in tracking:
            query.append(part)
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path or "/", "&".join(query), parts.fragment))


def is_discovery_item(item: dict[str, Any]) -> bool:
    return item.get("source_layer") == "discovery" or str(item.get("source_name", "")).startswith("Discovery:")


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


def linked_date_sources(candidate: Candidate) -> dict[str, str]:
    """A schedule and a call joined by discovery need two fetched citations."""
    schedule = candidate.evidence_sources.get("duration")
    deadline = evidence_url(candidate, "deadline")
    if (candidate.source_layer == "discovery" and schedule and deadline
            and document_key(schedule) != document_key(deadline)):
        return {"deadline": deadline, "duration": schedule}
    return {}


def record_origin(candidate: Candidate, field: str, url: str) -> None:
    """Replace the citation together with the accepted value, including old aliases."""
    keys = _SOURCE_KEYS.get(field, (field,))
    if field == "funding":
        candidate.evidence_excerpts.pop("funding_scope", None)
    candidate.evidence_sources = {**candidate.evidence_sources, **dict.fromkeys(keys, url)}
