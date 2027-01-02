"""Official quotations and their original sources, shared by details and public projections."""
from __future__ import annotations

from urllib.parse import urlsplit

from .application_documents import MATERIALS, REFERENCES, material_origin
from .applicant_evidence import SCOPE, scope_origin
from .decision_notes import decision_quotes
from .evidence import document_key, evidence_url, is_discovery_track, registered_attendance_quote, supplement_sources
from .models import Candidate
from .nomination_evidence import verified_nomination_source
from .residential_costs import shared_airfare
from .track_scope import validated_track_scope
from .urls import safe_external_url


EVIDENCE_FIELDS = (
    ("deadline", "detail.deadline", "Application deadline"),
    ("duration", "table.duration", "Duration"),
    ("fee", "detail.fee.evidence", "Fee evidence"),
    ("funding", "detail.funding.evidence", "Funding evidence"),
    ("funding_scope", "detail.participant_costs.evidence", "Costs paid by participants"),
    ("eligibility", "detail.eligibility.evidence", "Eligibility evidence"),
    (SCOPE, "detail.scope.evidence", "Additional applicant requirements"),
    ("track_scope", "detail.track.scope.evidence", "Country eligibility for this track"),
    ("organizer", "detail.organizer.evidence", "Organizing team"),
    ("coordinator", "detail.coordinator.evidence", "Course coordinator"),
    ("application_link", "detail.application.evidence", "How to apply"),
    ("mode", "detail.attendance.evidence", "Attendance details"),
    (MATERIALS, "detail.materials.evidence", "Application materials"),
    (REFERENCES, "detail.references.evidence", "Reference requirements"),
    ("application_instructions", "detail.track.application", "How to apply for this track"),
)


def eligibility_reference(primary: str, origin: str) -> str:
    """Keep a same-host eligibility link attached to its original edition."""
    primary = safe_external_url(primary)
    origin = safe_external_url(origin)
    if not primary or not origin or document_key(origin) == document_key(primary):
        return primary
    parts = urlsplit(origin)
    if (parts.scheme == "https" and parts.hostname == urlsplit(primary).hostname
            and parts.username is None and parts.port in (None, 443)):
        return origin
    return primary


def eligibility_source_url(candidate: Candidate) -> str:
    """A registered FAQ can support a summary without supplying a literal quote."""
    primary = safe_external_url(candidate.source_url)
    quote = candidate.evidence_excerpts.get("eligibility", "").strip()
    if not primary or not (candidate.eligibility.strip() or quote):
        return primary
    if candidate.source_layer == "discovery":
        if candidate.discovery_verified and quote:
            return supplement_sources(candidate).get("eligibility") or primary
        return primary
    origin = evidence_url(candidate, "eligibility")
    if verified_nomination_source(candidate, origin):
        return origin
    return eligibility_reference(primary, origin)


def _official_evidence(candidate: Candidate) -> dict[str, dict[str, str]]:
    """Prefer field-specific quotations, keeping older editions' evidence intact."""
    items = {}
    supplements = supplement_sources(candidate)
    # The eligibility summary may be editorial or translated, never quote it.
    legacy_quotes = {
        "deadline": candidate.deadline_evidence, "duration": candidate.duration_evidence,
        "fee": candidate.fee_evidence, "funding": candidate.funding_evidence,
    }
    for key, label, title in EVIDENCE_FIELDS:
        if key == "funding_scope" and not shared_airfare(candidate):
            continue
        if key == "mode" and candidate.source_layer != "discovery":
            if not registered_attendance_quote(candidate):
                continue
        elif key in {"organizer", "coordinator", "application_link", "mode"}:
            expected = candidate.application_link if key in {"coordinator", "application_link"} else candidate.source_url
            if (candidate.source_layer != "discovery" or not candidate.discovery_verified
                    or not safe_external_url(expected) or is_discovery_track(candidate)
                    or document_key(candidate.evidence_sources.get(key, "")) != document_key(expected)
                    or key == "organizer" and candidate.evidence_excerpts.get(key) != candidate.organizer
                    or key != "organizer" and "application_institution" not in candidate.evidence_excerpts):
                continue
        if key == "track_scope" and not validated_track_scope(candidate):
            continue
        if key == SCOPE and not scope_origin(candidate):
            continue
        if key in (MATERIALS, REFERENCES) and not material_origin(candidate, key):
            continue
        if key == "application_instructions" and (
            not is_discovery_track(candidate) or not candidate.discovery_verified
            or candidate.evidence_sources.get(key) != candidate.application_link
        ):
            continue
        excerpt = candidate.evidence_excerpts.get(key, "").strip()
        text = excerpt or legacy_quotes.get(key, "").strip()
        if not text:
            continue
        if excerpt and key in supplements:
            # An unverified supplement must not inherit the main page's URL.
            url = supplements[key]
            if not url:
                continue
        else:
            url = safe_external_url(evidence_url(candidate, key))
        items[key] = {"key": key, "label": label, "title": title, "text": text, "url": url}
    for key, origin, quote in decision_quotes(candidate):
        title = {
            "decision_places": "Places and quotas",
            "decision_selection": "Selection criteria",
            "decision_cost": "Expenses and reimbursement",
            "decision_history": "Past cohorts",
        }[key]
        items[key] = {"key": key, "label": f"detail.{key}.evidence", "title": title, "text": quote, "url": origin}
    return items
