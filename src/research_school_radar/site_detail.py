from __future__ import annotations

from datetime import date
from typing import Any
from urllib.parse import urlsplit

from .evidence import document_key, evidence_url, is_discovery_track, registered_attendance_quote, supplement_sources
from .guide_selection import Guide
from .localization import attendance_label, date_zh, financial_summary_zh, mode_zh, status_zh, topics_label_zh
from .models import Candidate
from .detail_content import normalize_detail_sections
from .publication import is_archive_candidate
from .programme_catalog import edition_identity
from .run_date import current_date
from .site_assets import render_template
from .site_components import (
    bilingual,
    candidate_status,
    deadline_cell,
    duration_label,
    duration_label_zh,
    financial_summary_short,
    public_location,
    public_location_zh,
    session_details,
)
from .site_layout import footer_section, site_nav
from .site_localization import language_urls
from .site_paths import candidate_detail_href
from .site_seo import SITE_URL, event_jsonld_block, seo_description, seo_head
from .urls import safe_external_url
from .utils import topics_label


EVIDENCE_FIELDS = (
    ("deadline", "detail.deadline", "Application deadline"),
    ("duration", "table.duration", "Duration"),
    ("fee", "detail.fee.evidence", "Fee evidence"),
    ("funding", "detail.funding.evidence", "Funding evidence"),
    ("eligibility", "detail.eligibility.evidence", "Eligibility evidence"),
    ("organizer", "detail.organizer.evidence", "Organizing team"),
    ("coordinator", "detail.coordinator.evidence", "Course coordinator"),
    ("application_link", "detail.application.evidence", "How to apply"),
    ("mode", "detail.attendance.evidence", "Attendance details"),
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
    return eligibility_reference(primary, evidence_url(candidate, "eligibility"))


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
    return items


def render_opportunity_detail(
    candidate: Candidate,
    site_config: dict[str, Any] | None = None,
    *,
    programme_href: str = "",
    related_guides: list[Guide] | None = None,
) -> str:
    official = safe_external_url(candidate.application_link) or safe_external_url(candidate.source_url)
    status_label, status_class = candidate_status(candidate)
    badge = bilingual(status_label, status_zh(status_label))
    if status_class == "competitive":
        badge = bilingual("Competitive funding · not guaranteed", "竞争性资助 · 不保证获得")
    has_session_deadlines = any(session.application_deadline for session in candidate.sessions)
    deadline = candidate.deadline.strftime("%d %b %Y") if candidate.deadline else "Deadline uncertain"
    deadline_cn = date_zh(candidate.deadline, uncertain="截止日期待确认")
    duration = duration_label(candidate)
    duration_cn = duration_label_zh(candidate)
    session_schedule = session_details(candidate) if candidate.sessions else ""
    location = public_location(candidate.location) or "Location uncertain"
    location_cn = candidate.location_zh.strip() or public_location_zh(candidate.location)
    topics = topics_label(candidate.topic_keywords) or "Research training"
    topics_cn = topics_label_zh(candidate.topic_keywords) or "科研训练"
    summary = candidate.summary.strip() or candidate.recommendation_reason.strip()
    if not summary:
        attribution = f" from {candidate.organizer}" if candidate.organizer else ""
        summary = f"A {candidate.type or 'research training opportunity'}{attribution}."
    evidence = _official_evidence(candidate)
    credit = candidate.organizer
    credit_cn = candidate.organizer_zh or credit
    if "organizer" in evidence and credit.startswith(("Local organisers: ", "Local organizers: ")):
        credit_cn = "当地组织者：" + credit.split(": ", 1)[1]
    if not credit and "application_link" in evidence:
        institution = candidate.evidence_excerpts.get("application_institution")
        if institution and institution in candidate.evidence_excerpts.get("application_notice", ""):
            credit = f"Applications via {institution}"
            credit_cn = f"由 {institution} 受理申请"
    mode, mode_cn = attendance_label(candidate) if "mode" in evidence else (candidate.mode, mode_zh(candidate.mode))
    eligibility = candidate.eligibility.strip() or evidence.get("eligibility", {}).get("text", "")
    qualification = candidate.recommendation_reason.strip() or financial_summary_short(candidate)
    canonical = SITE_URL + candidate_detail_href(candidate)
    archived = is_archive_candidate(candidate)
    unconfirmed = not archived and (candidate.is_past or candidate.deadline_status != "open")
    calendar = ""
    if not archived and not unconfirmed and candidate.deadline:
        calendar = deadline_cell(candidate.deadline, candidate.title, official, show_date=False)
    meta_description = seo_description(
        f"{candidate.title}. {summary} Dates: {duration}; location: {location}; "
        f"funding or fee: {financial_summary_short(candidate)}."
    )
    updated = current_date(date.today).isoformat()
    return render_template(
        "detail.html",
        title=candidate.title,
        title_zh=candidate.title_zh or candidate.title,
        seo_head=seo_head(
            canonical,
            meta_description,
            site_config or {},
            title=candidate.title,
            asset_prefix="../",
            og_type="article",
            image_alt=f"{candidate.title} on Summa",
            alternates=language_urls(candidate_detail_href(candidate)),
        ),
        jsonld=event_jsonld_block(candidate, public_location=public_location),
        nav=site_nav(home="../index.html", root="../"),
        programme_href=programme_href,
        edition_id=edition_identity(candidate),
        archived=archived,
        unconfirmed=unconfirmed,
        status_class=status_class,
        status=badge,
        status_as_of=updated,
        has_session_deadlines=has_session_deadlines,
        deadline_iso=candidate.deadline.isoformat() if candidate.deadline else "",
        bilingual_title=bilingual(candidate.title, candidate.title_zh),
        organization=bilingual(
            " · ".join(filter(None, (credit, location))),
            " · ".join(filter(None, (credit_cn, location_cn))),
        ),
        duration=bilingual(duration, duration_cn),
        deadline=bilingual(deadline, deadline_cn),
        mode=bilingual(mode or "Mode uncertain", mode_cn),
        summary=bilingual(summary, candidate.summary_zh),
        eligibility_source=eligibility_source_url(candidate),
        related_guides=related_guides,
        eligibility=bilingual(
            eligibility or "No specific eligibility criteria were confirmed in the available evidence.",
            candidate.eligibility_zh or ("" if eligibility else "现有官方资料中未核实到具体资格限制。"),
        ),
        qualification=bilingual(qualification, candidate.recommendation_reason_zh or financial_summary_zh(candidate)),
        evidence_items=evidence.values(),
        detail_sections=[dict(section, paragraphs=list(zip(section['text'].split('\n\n'),
                                                          section['text_zh'].split('\n\n'))))
                         for section in normalize_detail_sections(candidate.detail_sections)],
        source_url=safe_external_url(candidate.source_url),
        official_url=official,
        financial_summary=bilingual(financial_summary_short(candidate), financial_summary_zh(candidate)),
        session_schedule=session_schedule,
        location=bilingual(location, location_cn),
        topics=bilingual(topics, topics_cn),
        calendar=calendar,
        footer=footer_section(updated, root="../"),
    )
