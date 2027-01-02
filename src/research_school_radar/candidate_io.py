from __future__ import annotations

from dataclasses import MISSING, asdict, fields
from datetime import date
from typing import Any

from .models import Candidate, ProgrammeSession
from .utils import html_to_text


CANDIDATE_SNAPSHOT_SCHEMA_VERSION = 2
_RICH_TEXT_FIELDS = {"summary", "eligibility", "summary_zh", "eligibility_zh"}


def candidate_to_dict(candidate: Candidate) -> dict[str, Any]:
    raw = asdict(candidate)
    raw.pop("reviewed_form", None)
    raw.pop("reviewed_call", None)
    # Published identifiers belong to curated rows only, outside the scanner schema.
    raw.pop("detail_digest", None)
    raw.pop("edition_id", None)
    for key in _RICH_TEXT_FIELDS:
        raw[key] = html_to_text(str(raw.get(key, "")))
    for key in ["start_date", "end_date", "deadline", "first_seen", "application_opens"]:
        value = raw[key]
        raw[key] = value.isoformat() if value else None
    raw["sessions"] = [
        {
            "name": session.name,
            "start_date": session.start_date.isoformat(),
            "end_date": session.end_date.isoformat(),
            "application_deadline": (
                session.application_deadline.isoformat()
                if session.application_deadline
                else None
            ),
        }
        for session in candidate.sessions
    ]
    raw["is_new"] = candidate.is_new
    return raw


def candidate_from_mapping(item: dict[str, Any]) -> Candidate:
    kwargs: dict[str, Any] = {}
    for field in fields(Candidate):
        if field.name in {"reviewed_form", "reviewed_call"}:
            continue
        if field.name in item:
            value = item[field.name]
        elif field.default is not MISSING:
            value = field.default
        elif field.default_factory is not MISSING:  # type: ignore[attr-defined]
            value = field.default_factory()  # type: ignore[misc]
        else:
            raise ValueError(f"Generated candidate is missing required field: {field.name}")
        kwargs[field.name] = _coerce_candidate_value(field.name, value)
    return Candidate(**kwargs)


def coerce_date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    if not value:
        return None
    return date.fromisoformat(str(value))


def _coerce_candidate_value(name: str, value: Any) -> Any:
    if name == 'detail_sections':
        from .detail_content import normalize_detail_sections
        return normalize_detail_sections(value)
    if name in {"topic_evidence", "evidence_excerpts", "evidence_sources"}:
        return {str(key): str(text) for key, text in value.items()} if isinstance(value, dict) else {}
    if name in {"start_date", "end_date", "deadline", "first_seen", "application_opens"}:
        return coerce_date(value)
    if name in {
        "funding_type",
        "source_conflicts",
        "topic_keywords",
        "primary_topics",
        "secondary_topics",
        "failed_hard_conditions",
        "failed_recommendation_conditions",
        "score_explanation",
    }:
        return [str(item) for item in value] if isinstance(value, list) else []
    if name == "sessions":
        if not isinstance(value, list):
            return []
        sessions: list[ProgrammeSession] = []
        for item in value:
            if not isinstance(item, dict):
                continue
            start = coerce_date(item.get("start_date"))
            end = coerce_date(item.get("end_date"))
            deadline = coerce_date(item.get("application_deadline"))
            name_value = str(item.get("name", "")).strip()
            if name_value and start is not None and end is not None and end >= start:
                sessions.append(ProgrammeSession(name_value, start, end, deadline))
        return sessions
    if name == "duration_days":
        return int(value) if value not in {None, ""} else None
    if name == "fee_eur":
        return float(value) if value not in {None, ""} else None
    if name in {"score", "extraction_confidence"}:
        return float(value or 0)
    if name == "funding_available":
        return bool(value) if value is not None else None
    if value is None:
        return ""
    if name in _RICH_TEXT_FIELDS:
        return html_to_text(str(value))
    return value
