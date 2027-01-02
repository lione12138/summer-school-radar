from __future__ import annotations

import re
from datetime import date
from typing import Any

from .application_brief import application_brief
from .guide_selection import Guide
from .localization import attendance_label, date_zh, financial_summary_zh, mode_zh, status_zh, topics_label_zh
from .models import Candidate
from .detail_content import edition_sections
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
from .site_cutoff import application_cutoff
from .site_evidence import (
    EVIDENCE_FIELDS as EVIDENCE_FIELDS,
    _official_evidence,
    eligibility_reference as eligibility_reference,
    eligibility_source_url,
)
from .site_layout import footer_section, site_nav
from .site_localization import language_urls
from .site_paths import candidate_detail_href
from .site_seo import SITE_URL, event_jsonld_block, seo_description, seo_head
from .urls import safe_external_url
from .utils import topics_label


def _summary_text(value: str) -> str:
    """Drop inline navigation hints from prose without changing the audited quote."""
    return re.sub(r"[ \t]*(?:\(opens in a new tab\)|（在新标签页中打开）)", "", value, flags=re.I).strip()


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
    summary = _summary_text(candidate.summary) or candidate.recommendation_reason.strip()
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
    sections = [dict(s, paragraphs=list(zip(s['text'].split('\n\n'), s['text_zh'].split('\n\n'))))
                for s in edition_sections(candidate)]
    # Move a unique, edition-bound note into an otherwise empty panel. The
    # reviewed record, evidence, search filters and API stay unchanged.
    panels = {}
    for key, existing in (("overview", candidate.summary), ("audience", eligibility)):
        matches = [s for s in sections if s.get("check") == key]
        if not existing.strip() and len(matches) == 1:
            panels[key] = matches[0]
            sections.remove(matches[0])
    qualification = candidate.recommendation_reason.strip() or financial_summary_short(candidate)
    canonical = SITE_URL + candidate_detail_href(candidate)
    archived = is_archive_candidate(candidate)
    unconfirmed = not archived and (candidate.is_past or candidate.deadline_status != "open")
    calendar = ""
    cutoff = None if archived or unconfirmed else application_cutoff(candidate, evidence)
    if not archived and not unconfirmed and candidate.deadline:
        calendar = deadline_cell(candidate.deadline, candidate.title, official, show_date=False, cutoff=cutoff)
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
        cutoff=cutoff,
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
        summary=bilingual(summary, _summary_text(candidate.summary_zh)),
        eligibility_source=eligibility_source_url(candidate),
        brief=application_brief(candidate, evidence) if not archived and not unconfirmed else [],
        related_guides=related_guides,
        eligibility=bilingual(
            eligibility or "No specific eligibility criteria were confirmed in the available evidence.",
            candidate.eligibility_zh or ("" if eligibility else "现有官方资料中未核实到具体资格限制。"),
        ),
        qualification=bilingual(qualification, candidate.recommendation_reason_zh or financial_summary_zh(candidate)),
        evidence_items=evidence.values(),
        detail_sections=sections,
        editorial_panels=panels,
        source_url=safe_external_url(candidate.source_url),
        official_url=official,
        financial_summary=bilingual(financial_summary_short(candidate), financial_summary_zh(candidate)),
        session_schedule=session_schedule,
        location=bilingual(location, location_cn),
        topics=bilingual(topics, topics_cn),
        calendar=calendar,
        footer=footer_section(updated, root="../"),
    )
