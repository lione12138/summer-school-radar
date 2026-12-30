from __future__ import annotations

from datetime import date
from typing import Any

from .application_brief import ApplicationChecklist, application_checklist
from .application_conditions import ApplicationConditions, application_conditions
from .audience_facets import audience_levels
from .browse_topics import browse_candidate, candidate_topics
from .run_date import current_date
from .models import Candidate
from .financial_normalization import financial_terms
from .localization import financial_summary_zh
from .programme_catalog import edition_identity, programme_identity, programme_path
from .programme_sessions import duration_bounds_fields
from .publication import (
    is_archive_candidate,
    public_tier,
    is_upcoming_candidate,
)
from .site_components import financial_summary_short, public_location
from .site_cutoff import application_cutoff
from .site_filters import support_types
from .site_freshness import site_freshness
from .site_paths import candidate_detail_href
from .site_localization import language_urls
from .site_seo import DATA_LICENSE, DATA_LICENSE_URL, SITE_URL
from .urls import safe_external_url
from .venue_facets import venue_facets


def public_api_payload(
    candidates: list[Candidate],
    programme_by_edition: dict[str, dict[str, Any]] | None = None,
    *,
    upcoming_candidates: list[Candidate] | None = None,
    scan_manifest: object = None,
) -> dict[str, Any]:
    """Return the stable, presentation-safe subset published as Summa's API.

    Scanner evidence, failed rules, review notes, and advisory model fields stay
    in build artifacts rather than being mixed into the public product API.
    """
    today = current_date(date.today)
    freshness = site_freshness(scan_manifest, today=today)
    return {
        "_license": DATA_LICENSE,
        "_license_url": DATA_LICENSE_URL,
        "_attribution": "Summa",
        "_canonical": SITE_URL,
        "generated": today.isoformat(),
        "source_scan_date": _iso(freshness.source_scan_date),
        "deadline_refresh_date": freshness.deadline_refresh_date.isoformat(),
        "_citation": {
            "detail": {"en": "language_urls.en", "zh-Hans": "language_urls.zh-Hans"},
            "source": "source_url",
            "apply": "application_url",
            "guidance": (
                "Cite the localized Summa edition and the official source. Upcoming calls have no edition page. "
                "Check application_status, session deadlines, eligibility and funding conditions on the source "
                "before applying. Competitive funding is not guaranteed."
            ),
            "dates": (
                "source_scan_date is the last full site-wide scan, not verification of each listing. "
                "deadline_refresh_date is the date application status was recalculated."
            ),
        },
        "upcoming_calls": [
            {**_browse_fields(c, (programme_by_edition or {}).get(edition_identity(c))),
             "title": c.title, "title_zh": c.title_zh, "type": c.type, "application_status": "not_open",
             "application_opens": _iso(c.application_opens),
             "application_deadline": _iso(c.deadline), "duration_days": c.duration_days,
             **duration_bounds_fields(c),
             "flexible_research_dates": c.flexible_research_dates,
             "official_url": safe_external_url(c.source_url), "opening_evidence": c.opening_evidence}
            for c in (upcoming_candidates or []) if is_upcoming_candidate(c)
        ],
        "opportunities": [
            _public_record(
                candidate,
                (programme_by_edition or {}).get(edition_identity(candidate)),
            )
            for candidate in candidates
        ],
    }


def _browse_fields(
    candidate: Candidate, programme: dict[str, Any] | None, *, benefits: list[str] | None = None,
) -> dict[str, Any]:
    """Shared discovery fields for both sides of the application opening date."""
    place = venue_facets(candidate)
    return {
        "id": candidate.identity_key or candidate_detail_href(candidate).removesuffix(".html"),
        "edition_id": edition_identity(candidate),
        "programme_id": programme["id"] if programme else programme_identity(candidate),
        "source_url": safe_external_url(candidate.source_url),
        "application_url": safe_external_url(candidate.application_link),
        "countries": list(place.countries),
        "cities": list(place.cities),
        "venues": list(place.venues),
        "location_basis": place.basis,
        "levels": audience_levels(candidate),
        "benefits": support_types(candidate) if benefits is None else benefits,
        "filter_topics": [t.lower() for t in candidate_topics(candidate)],
    }


def _public_record(candidate: Candidate, programme: dict[str, Any] | None) -> dict[str, Any]:
    candidate = browse_candidate(candidate)
    archived = is_archive_candidate(candidate)
    current = public_tier(candidate)
    cutoff = None if archived else application_cutoff(candidate)
    conditions = ApplicationConditions() if archived else application_conditions(candidate)
    checklist = (ApplicationChecklist([], support_types(candidate)) if archived
                 else application_checklist(candidate, conditions=conditions))
    # Keep the original broad API category for consumers of schema v1.
    tier = "programme-library" if archived else {
        "funded": "funded-or-low-fee", "low-fee": "funded-or-low-fee",
        "competitive": "competitive-funding", "self-funded": "verified-self-funded",
        "unresolved": "official-listing",
    }.get(current, "unclassified")
    detail_path = candidate_detail_href(candidate)
    programme_url = SITE_URL + programme_path(programme) if programme else None
    return {
        **_browse_fields(candidate, programme, benefits=checklist.benefits),
        "programme_url": programme_url,
        "programme_language_urls": language_urls(programme_path(programme)) if programme else None,
        "url": SITE_URL + detail_path,
        "language_urls": language_urls(detail_path),
        "official_url": safe_external_url(candidate.application_link) or safe_external_url(candidate.source_url),
        "title": candidate.title,
        "title_zh": candidate.title_zh,
        "type": candidate.type,
        "organizer": candidate.organizer,
        "organizer_zh": candidate.organizer_zh,
        "location": public_location(candidate.location),
        "location_zh": candidate.location_zh,
        "mode": candidate.mode,
        "start_date": _iso(candidate.start_date),
        "end_date": _iso(candidate.end_date),
        "duration_days": candidate.duration_days,
        **duration_bounds_fields(candidate),
        "flexible_research_dates": candidate.flexible_research_dates,
        "application_deadline": _iso(candidate.deadline),
        **({"application_cutoff": cutoff} if cutoff else {}),
        "application_status": "closed" if archived else candidate.deadline_status,
        "access_flags": list(conditions.access),
        "application_checks": checklist.checks,
        "application_brief": checklist.rows,
        "directory_tier": tier,
        "funding_tier": current or None,
        "financial_summary": financial_summary_short(candidate),
        "financial_summary_zh": financial_summary_zh(candidate),
        "fee": candidate.fee,
        "fee_eur": candidate.fee_eur,
        "funding_available": candidate.funding_available,
        "funding_type": candidate.funding_type,
        "funding_scope": candidate.funding_scope,
        "financial_terms": financial_terms(candidate).public_dict(),
        "topics": candidate.topic_keywords,
        "primary_topics": candidate.primary_topics,
        "secondary_topics": candidate.secondary_topics,
        "summary": candidate.summary,
        "summary_zh": candidate.summary_zh,
        "eligibility": candidate.eligibility,
        "eligibility_zh": candidate.eligibility_zh,
        "sessions": [
            {
                "name": session.name,
                "start_date": session.start_date.isoformat(),
                "end_date": session.end_date.isoformat(),
                "application_deadline": _iso(session.application_deadline),
            }
            for session in candidate.sessions
        ],
    }


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value is not None else None
