from __future__ import annotations

from datetime import date
from typing import Any

from .evidence import evidence_url, is_discovery_track, supplement_sources
from .localization import date_zh, financial_summary_zh, mode_zh, status_zh, topics_label_zh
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


def _official_evidence(candidate: Candidate) -> dict[str, dict[str, str]]:
    """Prefer field-specific quotations, keeping older editions' evidence intact."""
    items = {}
    supplements = supplement_sources(candidate)
    for key, label, title, legacy in (
        ("deadline", "detail.deadline", "Application deadline", candidate.deadline_evidence),
        ("duration", "table.duration", "Duration", candidate.duration_evidence),
        ("fee", "detail.fee.evidence", "Fee evidence", candidate.fee_evidence),
        ("funding", "detail.funding.evidence", "Funding evidence", candidate.funding_evidence),
        # The eligibility summary may be editorial or translated, never quote it.
        ("eligibility", "detail.eligibility.evidence", "Eligibility evidence", ""),
        ("application_instructions", "detail.track.application", "How to apply for this track", ""),
    ):
        if key == "application_instructions" and (
            not is_discovery_track(candidate) or not candidate.discovery_verified
            or candidate.evidence_sources.get(key) != candidate.application_link
        ):
            continue
        excerpt = candidate.evidence_excerpts.get(key, "").strip()
        text = excerpt or legacy.strip()
        if not text:
            continue
        if excerpt and key in supplements:
            # An unverified supplement must not inherit the main page's URL.
            url = supplements[key]
            if not url:
                continue
        else:
            url = safe_external_url(evidence_url(candidate, key))
        items[key] = {"label": label, "title": title, "text": text, "url": url}
    return items


def render_opportunity_detail(
    candidate: Candidate,
    site_config: dict[str, Any] | None = None,
    *,
    programme_href: str = "",
) -> str:
    official = safe_external_url(candidate.application_link) or safe_external_url(candidate.source_url)
    status_label, status_class = candidate_status(candidate)
    has_session_deadlines = any(session.application_deadline for session in candidate.sessions)
    deadline = candidate.deadline.strftime("%d %b %Y") if candidate.deadline else "Deadline uncertain"
    deadline_cn = date_zh(candidate.deadline, uncertain="截止日期待确认")
    if has_session_deadlines and candidate.deadline is not None:
        deadline = f"Latest session deadline: {deadline}"
        deadline_cn = f"最晚时段截止：{deadline_cn}"
    duration = duration_label(candidate)
    duration_cn = duration_label_zh(candidate)
    session_schedule = session_details(candidate) if candidate.sessions else ""
    location = public_location(candidate.location) or "Location uncertain"
    location_cn = candidate.location_zh.strip() or public_location_zh(candidate.location)
    topics = topics_label(candidate.topic_keywords) or "Research training"
    topics_cn = topics_label_zh(candidate.topic_keywords) or "科研训练"
    summary = candidate.summary.strip() or candidate.recommendation_reason.strip()
    if not summary:
        summary = f"A {candidate.type or 'research training opportunity'} from {candidate.organizer}."
    evidence = _official_evidence(candidate)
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
        status=bilingual(status_label, status_zh(status_label)),
        bilingual_title=bilingual(candidate.title, candidate.title_zh),
        organization=bilingual(
            f"{candidate.organizer} · {location}",
            f"{candidate.organizer_zh or candidate.organizer} · {location_cn}",
        ),
        duration=bilingual(duration, duration_cn),
        deadline=bilingual(deadline, deadline_cn),
        mode=bilingual(candidate.mode or "Mode uncertain", mode_zh(candidate.mode)),
        summary=bilingual(summary, candidate.summary_zh),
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
