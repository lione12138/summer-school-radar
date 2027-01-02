"""Project manually verified calls onto the existing publication rules after AI processing."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from math import isfinite
from typing import Any

from .run_date import current_date
from .candidate_io import coerce_date
from .detail_content import normalize_detail_sections
from .filter import apply_hard_filters
from .models import Candidate
from .rank import canonical_url
from .urls import safe_external_url


@dataclass(slots=True, kw_only=True)
class RepointedCandidate(Candidate):
    """Keep an existing edition's public identifiers without retaining a retired URL."""

    detail_digest: str
    edition_id: str

    def __post_init__(self) -> None:
        if not (isinstance(self.detail_digest, str) and re.fullmatch(r"[0-9a-f]{8}", self.detail_digest)
                and isinstance(self.edition_id, str) and re.fullmatch(r"edition:[0-9a-f]{16}", self.edition_id)):
            raise ValueError("Invalid curated published_identity")


def _curated_candidate(row: dict[str, Any], **fields: Any) -> Candidate:
    if "published_identity" not in row:
        return Candidate(**fields)
    identity = row["published_identity"]
    if not isinstance(identity, dict) or identity.keys() != {"detail_digest", "edition_id"}:
        raise ValueError("Expected both detail_digest and edition_id in curated published_identity")
    return RepointedCandidate(**fields, **identity)


def curated_status(row: dict[str, Any], *, as_of: date | None = None) -> str:
    today = as_of or current_date(date.today)
    deadline = coerce_date(row.get("application_deadline") or row.get("deadline"))
    start = coerce_date(row.get("start_date"))
    opens = coerce_date(row.get("application_opens"))
    status = str(row.get("deadline_status", "")).strip().lower()
    if status == "closed" or (deadline and deadline < today) or (start and start <= today):
        return "closed"
    if not deadline or (opens and (not row.get("opening_evidence") or opens > deadline)):
        return "uncertain"
    if opens:
        return "not_open" if today < opens else "open"
    return status if status in {"closed", "not_open"} else "open"


def reviewed_candidates(records: list[dict[str, Any]], profile: dict | None = None) -> list[Candidate]:
    result = []
    for row in records:
        if row.get("status") != "confirmed":
            continue
        start = coerce_date(row.get("start_date"))
        end = coerce_date(row.get("end_date"))
        deadline = coerce_date(row.get("application_deadline"))
        opens = coerce_date(row.get("application_opens"))
        url = safe_external_url(row.get("url"))
        link = safe_external_url(row.get("application_link") or url)
        if not (url and link and start and end and deadline and deadline <= start <= end):
            continue
        if opens and (opens > deadline or not row.get("opening_evidence")):
            continue
        days = (end - start).days + 1
        if row.get("duration_days", days) != days or not row.get("title") or not row.get("organizer"):
            continue
        if row.get("mode") not in {"in-person", "hybrid"} or not row.get("location"):
            continue
        funding = row.get("funding") or {}
        fee_eur = row.get("fee_eur")
        if fee_eur is not None and (not isfinite(fee_eur) or fee_eur < 0 or not row.get("fee")):
            continue
        if funding.get("available") is True and not funding.get("evidence"):
            continue
        scope = funding.get("scope", "")
        if funding.get("competitive"):
            scope = f"Competitive funding. {scope}".strip()
        status = curated_status(row)
        sections = normalize_detail_sections(row.get("detail_sections"))
        if row.get("summary") and row.get("notes") and row.get("notes_zh"):
            sections.append({
                "heading": "Application and practical details", "heading_zh": "申请材料与参加安排",
                "text": row["notes"], "text_zh": row["notes_zh"],
                "source_url": safe_external_url(row.get("application_info_url")) or url,
            })
        candidate = _curated_candidate(
            row,
            title=row["title"], organizer=row["organizer"], type=row.get("type", "research school"),
            source_layer="1", region_priority=row.get("region", "global"), location=row["location"],
            mode=row["mode"], start_date=start, end_date=end, duration_days=days,
            deadline=deadline, deadline_status=status, application_opens=opens,
            opening_evidence=row.get("opening_evidence", ""), programme_key=row.get("programme_key", ""),
            funding_available=funding.get("available"), funding_type=funding.get("type", []),
            funding_evidence=funding.get("evidence", ""), funding_scope=scope,
            financial_note_zh=row.get("financial_summary_zh", ""),
            topic_keywords=row.get("topics", []), eligibility=row.get("eligibility", ""),
            target_level=row.get("target_level", ""), fee=row.get("fee", ""), fee_eur=fee_eur,
            application_link=link, source_url=url, summary=row.get("summary") or row.get("notes", ""),
            summary_zh=row.get("summary_zh") or row.get("notes_zh", ""),
            title_zh=row.get("title_zh", ""), organizer_zh=row.get("organizer_zh", ""),
            location_zh=row.get("location_zh", ""), eligibility_zh=row.get("eligibility_zh", ""),
            deadline_evidence=row.get("deadline_evidence", ""), duration_evidence=row.get("duration_evidence", ""),
            fee_evidence=row.get("fee_evidence", ""), mode_evidence=row.get("mode_evidence", ""),
            first_seen=coerce_date(row.get("first_seen")), recommendation_reason="", risk_points="",
            evidence_sources={
                "funding": safe_external_url(funding.get("url")) or url,
                "deadline": safe_external_url(row.get("application_info_url")) or url,
                "duration": safe_external_url(row.get("duration_url")) or url,
            },
            detail_sections=sections,
        )
        candidate = apply_hard_filters(candidate, profile or {})
        if isinstance(review := row.get("decision_review"), dict) and set(review) == {"reviewed_facts", "items"}:
            from .call_notes import bind_call_notes

            bind_call_notes(candidate, [dict(
                url=url, edition_year=start.year, reviewed_facts=review["reviewed_facts"],
                application_notes=review["items"],
            )], curated=True)
        result.append(candidate)
    return result


def call_key(candidate: Candidate) -> tuple[str, date | None]:
    return (canonical_url(candidate.source_url), candidate.start_date)
