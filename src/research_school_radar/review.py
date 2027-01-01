from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Any

from .run_date import current_date
from .ai_review import ai_advisory_for_candidate
from .models import Candidate
from .financial_normalization import financial_review_reasons, financial_terms
from .financial_evidence import benefit_facts
from .evidence import document_key
from .atomic_io import write_text_atomic
from .utils import is_too_short


FIELD_NAMES = {
    "detail_sections",
    "title",
    "programme_key",
    "type",
    "organizer",
    "location",
    "mode",
    "start_date",
    "end_date",
    "duration_days",
    "deadline",
    "deadline_status",
    "funding_available",
    "funding_type",
    "funding_scope",
    "financial_note_zh",
    "funding_evidence",
    "topic_keywords",
    "primary_topics",
    "secondary_topics",
    "topic_evidence",
    "evidence_sources",
    "eligibility",
    "target_level",
    "fee",
    "fee_eur",
    "application_link",
    "summary",
    "title_zh",
    "organizer_zh",
    "summary_zh",
    "eligibility_zh",
    "location_zh",
    "recommendation_reason_zh",
    "risk_points_zh",
    "financial_access_status",
    "deadline_evidence",
    "duration_evidence",
    "fee_evidence",
    "mode_evidence",
    "extraction_confidence",
}

REVIEWABLE_FAILURES = {
    "official source contains conflicting programme facts",
    "application deadline is after programme start",
    "application deadline is uncertain",
    "duration is uncertain",
    "funding is not explicit and fee is uncertain",
    "funding is not explicit and fee equivalence is uncertain",
    "in-person status is uncertain",
    "topic relevance is uncertain",
}

GENERIC_REVIEW_TITLES = {
    "application process",
    "application",
    "apply",
    "useful information",
    "tuition fees, scholarships and financial support",
    "tuition fees",
    "scholarships & awards",
    "key dates & application",
}

_TRANSLATED_CANONICAL_FIELDS = {
    "title": "title_zh",
    "organizer": "organizer_zh",
    "location": "location_zh",
    "summary": "summary_zh",
    "eligibility": "eligibility_zh",
    "recommendation_reason": "recommendation_reason_zh",
    "risk_points": "risk_points_zh",
}
_DERIVED_TRANSLATION_INPUTS = {
    "deadline",
    "deadline_status",
    "duration_days",
    "fee",
    "fee_eur",
    "funding_available",
    "funding_evidence",
    "funding_scope",
    "funding_type",
    "mode",
    "target_level",
    "topic_keywords",
}


def load_overrides(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    from .utils import load_yaml

    data = load_yaml(path)
    overrides = data.get("overrides", [])
    if not isinstance(overrides, list):
        return []
    rules = [item for item in overrides if isinstance(item, dict)]
    if data.get("require_edition_scope"):
        for index, rule in enumerate(rules, 1):
            if rule.get("edition_year") or str(rule.get("identity_key") or "").strip():
                continue
            stable_names = {"organizer", "organizer_zh", "title_zh", "programme_key"}
            if set(rule.get("fields", {})) - stable_names:
                raise ValueError(f"{path}: override {index} requires edition_year or an edition identity_key")
    return rules


def apply_overrides(candidates: list[Candidate], overrides: list[dict[str, Any]]) -> list[Candidate]:
    from .call_notes import bind_call_notes

    # Read-only application instructions cannot also update a record or suppress it.
    notes: dict[str, list[dict]] = {}
    edits = []
    for rule in overrides:
        if "application_notes" in rule or "reviewed_facts" in rule:
            if set(rule) != {"url", "edition_year", "reviewed_facts", "application_notes"}:
                raise ValueError("An application note requires an exact URL, edition year and reviewed facts only")
            notes.setdefault(str(rule.get("url", "")), []).append(rule)
        else:
            edits.append(rule)
    kept: list[Candidate] = []
    for candidate in candidates:
        matching = [override for override in edits if _matches(candidate, override)]
        if any(str(override.get("status", "")).lower() == "exclude" for override in matching):
            continue
        for override in matching:
            _apply_override(candidate, override)
        bind_call_notes(candidate, notes.get(candidate.source_url, []))
        kept.append(candidate)
    return kept


def build_review_queue(
    candidates: list[Candidate],
    limit: int | None = None,
    ai_items: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    reviewable = [candidate for candidate in candidates if _needs_review(candidate)]
    reviewable.sort(key=lambda item: (_review_priority(item), item.score), reverse=True)
    rows = [_review_item(candidate, ai_items) for candidate in reviewable]
    return rows if limit is None else rows[:limit]


def write_review_queue(path: Path, candidates: list[Candidate], ai_items: list[dict[str, Any]] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated": current_date(date.today).isoformat(),
        "review_queue": build_review_queue(candidates, ai_items=ai_items),
    }
    write_text_atomic(path, json.dumps(payload, indent=2, ensure_ascii=False, default=str) + "\n")


def with_current_normalization_review(payload: dict[str, Any], candidates: list[Candidate]) -> dict[str, Any]:
    """Add a live view without rewriting the historical scan or AI review."""
    result = deepcopy(payload)
    result['normalization_review'] = {
        'generated': current_date(date.today).isoformat(),
        'basis': 'current snapshot fields after maintainer corrections',
        'records': [_review_item(candidate) for candidate in candidates
                    if not candidate.is_past and not candidate.is_online_only
                    and financial_review_reasons(candidate)],
    }
    return result


def _matches(candidate: Candidate, override: dict[str, Any]) -> bool:
    identity_key = str(override.get("identity_key", "")).strip()
    if identity_key and identity_key != candidate.identity_key:
        return False
    if "edition_year" in override:
        fields = override.get("fields")
        sections = fields.get("detail_sections") if isinstance(fields, dict) else None
        if candidate.start_date is None or (isinstance(sections, list) and any(
                isinstance(s, dict) and str(s.get("starts", "")).startswith(("undated ", "flexible "))
                for s in sections)):
            from .detail_content import matches_undated_notes
            return matches_undated_notes(candidate, override)
        if str(candidate.start_date.year) != str(override["edition_year"]):
            return False
    if identity_key:
        # A URL or title can be reused by later editions and must not weaken
        # a more specific identity selector.
        return True
    url = str(override.get("url", "")).strip()
    if url:
        return document_key(url) == document_key(candidate.source_url)
    title = str(override.get("title", "")).strip().lower()
    if title and title in candidate.title.lower():
        return True
    contains = str(override.get("title_contains", "")).strip().lower()
    return bool(contains and contains in candidate.title.lower())


def _apply_override(candidate: Candidate, override: dict[str, Any]) -> None:
    fields = override.get("fields", {})
    if isinstance(fields, dict) and "detail_sections" in fields:
        form = override.get("reviewed_form")
        candidate.reviewed_form = None
        if (isinstance(form, str) and candidate.start_date and candidate.identity_key
                and override.get("identity_key") == candidate.identity_key
                and override.get("edition_year") == candidate.start_date.year
                and override.get("url") == candidate.source_url):
            candidate.reviewed_form = (candidate.source_url, form)
    if not isinstance(fields, dict):
        fields = {key: value for key, value in override.items() if key in FIELD_NAMES}
    if override.get("registration_notice"):
        _apply_registration_notice(candidate, override)
    before = {key: getattr(candidate, key) for key in fields if key in FIELD_NAMES and hasattr(candidate, key)}
    for key, value in fields.items():
        if key not in FIELD_NAMES:
            continue
        if key == "evidence_sources" and isinstance(value, dict):
            candidate.evidence_sources = {**candidate.evidence_sources, **value}
            continue
        setattr(candidate, key, _coerce_value(key, value))
    changed = {key for key, previous in before.items() if getattr(candidate, key) != previous}
    if "organizer_zh" in fields:
        candidate.organizer_zh_curated = bool(candidate.organizer_zh)
    elif "organizer" in changed:
        candidate.organizer_zh_curated = False
    if "topic_keywords" in changed:
        if "primary_topics" not in fields:
            candidate.primary_topics = []
        if "secondary_topics" not in fields:
            candidate.secondary_topics = []
        if "topic_evidence" not in fields:
            candidate.topic_evidence = {}
    for canonical, translated in _TRANSLATED_CANONICAL_FIELDS.items():
        if canonical in changed and translated not in fields:
            setattr(candidate, translated, "")
    if changed & _DERIVED_TRANSLATION_INPUTS:
        if "recommendation_reason_zh" not in fields:
            candidate.recommendation_reason_zh = ""
        if "risk_points_zh" not in fields:
            candidate.risk_points_zh = ""
    note = str(override.get("note", "")).strip()
    if note and "summary" not in fields:
        annotation = f"Override note: {note}"
        if annotation not in candidate.summary:
            candidate.summary = f"{candidate.summary} {annotation}".strip()
            if "summary_zh" not in fields:
                candidate.summary_zh = ""


def _apply_registration_notice(c: Candidate, rule: dict[str, Any]) -> None:
    """An edition-specific opening can postpone a call, never reopen it or replace other evidence."""
    import re
    from .date_extraction import _MONTH_NAME, _safe_parse_date

    quote = rule["registration_notice"]
    if (not isinstance(quote, str) or c.source_conflicts or c.sessions or not c.deadline
            or c.source_layer != "1" or not c.identity_key or not c.start_date
            or c.source_url != rule.get("url") or c.registry_id != c.source_url
            or rule.get("identity_key") != c.identity_key or rule.get("edition_year") != c.start_date.year
            or rule.get("registration_closes") != c.deadline.isoformat()
            or c.application_opens or c.opening_evidence or c.deadline_status != "open"):
        return
    match = re.fullmatch(rf"Registration opens on (\d{{1,2}} {_MONTH_NAME} 20\d\d)\.", quote)
    opens = _safe_parse_date(match[1]) if match else None
    if not opens or not current_date(date.today) < opens <= c.deadline < c.start_date:
        return
    c.application_opens, c.opening_evidence, c.deadline_status = opens, quote, "not_open"
    c.evidence_sources["opening_evidence"] = c.source_url


def _coerce_value(key: str, value: Any) -> Any:
    if key == 'detail_sections':
        from .detail_content import normalize_detail_sections
        return normalize_detail_sections(value)
    if key in {"start_date", "end_date", "deadline"}:
        return _parse_date(value)
    if key == "duration_days":
        return int(value) if value not in {None, ""} else None
    if key == "fee_eur":
        return float(value) if value not in {None, ""} else None
    if key in {"funding_available"}:
        return bool(value) if value is not None else None
    if key in {"funding_type", "topic_keywords", "primary_topics", "secondary_topics"}:
        if isinstance(value, list):
            return [str(item) for item in value if str(item).strip()]
        if isinstance(value, str) and value.strip():
            return [item.strip() for item in value.split(",") if item.strip()]
        return []
    if key == "extraction_confidence":
        return float(value)
    return value


def _parse_date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    if not value:
        return None
    return date.fromisoformat(str(value))


def _needs_review(candidate: Candidate) -> bool:
    if not candidate.is_past and not candidate.is_online_only and financial_review_reasons(candidate):
        return True
    if candidate.fully_qualified or candidate.is_online_only:
        return False
    if candidate.deadline_status in {"closed", "not_open"}:
        return False
    if candidate.duration_days is not None and is_too_short(candidate.duration_days):
        return False
    if candidate.duration_days is None and candidate.title.strip().lower() in GENERIC_REVIEW_TITLES:
        return False
    failures = [*candidate.failed_hard_conditions, *candidate.failed_recommendation_conditions]
    return any(reason in REVIEWABLE_FAILURES for reason in failures)


def _review_priority(candidate: Candidate) -> int:
    priority = 0
    if candidate.deadline_status == "open":
        priority += 4
    if candidate.duration_days is not None:
        priority += 2
    if candidate.funding_available is True or candidate.fee_eur is not None:
        priority += 2
    if candidate.topic_keywords:
        priority += 1
    return priority


def _review_item(candidate: Candidate, ai_items: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    raw = asdict(candidate)
    for key in ["start_date", "end_date", "deadline", "first_seen"]:
        value = raw[key]
        raw[key] = value.isoformat() if value else None
    item = {
        "title": candidate.title,
        "url": candidate.source_url,
        "organizer": candidate.organizer,
        "source_layer": candidate.source_layer,
        "location": candidate.location,
        "dates": {
            "start": raw["start_date"],
            "end": raw["end_date"],
            "duration_days": candidate.duration_days,
        },
        "deadline": raw["deadline"],
        "deadline_status": candidate.deadline_status,
        "financial_access_status": candidate.financial_access_status,
        "fee": candidate.fee,
        "fee_eur": candidate.fee_eur,
        "topics": candidate.topic_keywords,
        "needs_review": [
            *financial_review_reasons(candidate),
            *candidate.failed_hard_conditions,
            *candidate.failed_recommendation_conditions,
        ],
        "confidence": candidate.extraction_confidence,
        "confidence_kind": "heuristic_not_calibrated_probability",
        "field_completeness": sum((candidate.deadline is not None, candidate.duration_days is not None,
                                   candidate.fee_eur is not None or bool(candidate.funding_evidence),
                                   candidate.mode in {"in-person", "hybrid", "online"})) / 4,
        "financial_terms": financial_terms(candidate).public_dict(),
        "benefit_facts": [
            {**asdict(fact), "source_url": candidate.evidence_sources.get("funding_evidence", candidate.source_url)}
            for fact in benefit_facts(candidate.funding_evidence)
        ],
        "topic_evidence": candidate.topic_evidence,
        "evidence": {
            "deadline": candidate.deadline_evidence,
            "duration": candidate.duration_evidence,
            "fee": candidate.fee_evidence,
            "funding": candidate.funding_evidence,
            "mode": candidate.mode_evidence,
        },
    }
    item["ai_advisory"] = ai_advisory_for_candidate(candidate, ai_items)
    return item
