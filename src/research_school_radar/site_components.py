from __future__ import annotations

from datetime import date

from .run_date import current_date
from .localization import date_zh, duration_zh, region_zh
from .models import Candidate
from .financial_normalization import financial_terms
from .publication import is_archive_candidate, public_tier
from .programme_sessions import (
    programme_duration_label,
    programme_duration_label_zh,
    session_line_label,
    session_line_label_zh,
)
from .site_assets import render_template
from .site_calendar import calendar_data_url, calendar_filename, google_calendar_url, outlook_calendar_url
from .site_cutoff import application_cutoff
from .urls import safe_external_url
from .utils import format_duration, sanitize_location


def bilingual(en: str, zh: str) -> str:
    return render_template("components/bilingual.html", en=en, zh=zh.strip() or en)


def is_online_only(candidate: Candidate) -> bool:
    return candidate.is_online_only


def public_location(value: str) -> str:
    cleaned = sanitize_location(value, fallback="")
    if cleaned.strip().lower() == "continental europe":
        return "Europe"
    return cleaned


def public_location_zh(value: str) -> str:
    cleaned = sanitize_location(value, fallback="")
    if not cleaned:
        return "地点待确认"
    translated = region_zh(cleaned)
    if translated != cleaned:
        return translated
    displayed = public_location(cleaned)
    return region_zh(displayed) if displayed else "地点待确认"


def duration_label(candidate: Candidate) -> str:
    return programme_duration_label(candidate) or format_duration(
        candidate.start_date,
        candidate.end_date,
        candidate.duration_days,
    )


def duration_label_zh(candidate: Candidate) -> str:
    return programme_duration_label_zh(candidate) or duration_zh(candidate)


def duration_cell(candidate: Candidate) -> str:
    if not candidate.sessions:
        return bilingual(duration_label(candidate), duration_label_zh(candidate))
    return session_details(candidate)


def session_details(candidate: Candidate) -> str:
    sessions = [
        {"en": session_line_label(session), "zh": session_line_label_zh(session)}
        for session in candidate.sessions
    ]
    return render_template(
        "components/session_details.html",
        en=duration_label(candidate),
        zh=duration_label_zh(candidate),
        sessions=sessions,
    )


def candidate_deadline_cell(candidate: Candidate) -> str:
    return deadline_cell(
        candidate.deadline,
        candidate.title,
        candidate.source_url,
        cutoff=application_cutoff(candidate),
        latest_session=any(session.application_deadline for session in candidate.sessions),
    )


def deadline_cell(
    deadline: date | None, title: str, url: str, *, latest_session: bool = False, show_date: bool = True,
    cutoff: dict[str, str] | None = None,
) -> str:
    if deadline is None:
        return bilingual("uncertain", "待确认")
    safe_url = safe_external_url(url)
    google = google_calendar_url(deadline, title, safe_url, cutoff=cutoff)
    outlook = outlook_calendar_url(deadline, title, safe_url, cutoff=cutoff)
    ics = calendar_data_url(deadline, title, safe_url, cutoff=cutoff)
    filename = calendar_filename(title)
    deadline_en = f"Latest: {deadline.isoformat()}" if latest_session else deadline.isoformat()
    deadline_cn = f"最晚时段截止：{date_zh(deadline)}" if latest_session else date_zh(deadline)
    return render_template(
        "components/deadline.html",
        show_date=show_date,
        cutoff=cutoff,
        deadline_en=deadline_en,
        deadline_zh=deadline_cn,
        google=google,
        outlook=outlook,
        ics=ics,
        filename=filename,
    )


def financial_summary_short(candidate: Candidate) -> str:
    summary = candidate.financial_summary.replace(" · Apply on official page", "")
    if summary == "Funding or fee not stated":
        from .call_notes import reviewed_cost

        return reviewed_cost(candidate) or summary
    if (candidate.has_tiered_fee and candidate.funding_available is False
            and financial_terms(candidate).travel_support == "not_covered"):
        summary += " · Participants pay for travel"
    if candidate.funding_type and set(candidate.funding_type) <= {
        "accommodation support", "accommodation", "fee waiver", "tuition waiver", "meals",
    }:
        summary = summary.replace("amount not stated", "Check official coverage conditions")
    return summary


def candidate_status(candidate: Candidate) -> tuple[str, str]:
    tier = public_tier(candidate)
    if tier == "competitive":
        return "Competitive funding", "competitive"
    if tier == "funded":
        return "Funding offered", "qualified"
    if tier == "low-fee":
        from .financial_normalization import registration_only_free
        if registration_only_free(candidate):
            return "Free registration", "qualified"
        return "Low fee", "qualified"
    if tier == "self-funded":
        if financial_terms(candidate).fee_status == "provisional":
            return "Self-funded · fee provisional", "high-quality"
        return "Verified self-funded", "high-quality"
    if tier == "unresolved":
        return "Official listing", "found"
    if is_archive_candidate(candidate):
        start = candidate.start_date
        end = candidate.end_date or start
        today = current_date(date.today)
        if start is not None and start > today:
            return "Upcoming · applications closed", "found"
        if start is not None and start <= today and (end is None or end >= today):
            return "Ongoing · applications closed", "found"
        return "Past edition · applications closed", "found"
    return "Internal review", "found"


__all__ = [
    "bilingual",
    "candidate_deadline_cell",
    "candidate_status",
    "deadline_cell",
    "duration_cell",
    "duration_label",
    "duration_label_zh",
    "financial_summary_short",
    "is_online_only",
    "public_location",
    "public_location_zh",
    "session_details",
]
