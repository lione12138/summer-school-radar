from __future__ import annotations

import copy
import re
from datetime import date
from typing import Any, Sequence

from .evidence import (
    document_key, document_owners, is_discovery_item, is_discovery_track, linked_date_sources, record_origin,
    supplement_sources,
)
from .extract import onsite_registration_closed
from .fee_extraction import _fee_to_eur, fee_conflicts_with_evidence
from .filter import apply_hard_filters
from .financial_normalization import participant_travel_costs
from .models import Candidate
from .topic_taxonomy import classify_topics
from .rank import rank_candidates
from .run_date import current_date
from .urls import safe_external_url
from .utils import clean_space, sanitize_location


_UNKNOWN = {"", "unknown", "uncertain", "not stated", "n/a", "none", "null"}
_FATAL_NEW_ITEM_WARNINGS = {
    "event_past",
    "index_or_listing_page",
    "possibly_past_or_closed",
}
_FUNDING_RE = re.compile(
    r"\b(scholarship|bursary|grant|funding|financial support|travel support|stipend|waiver)\b",
    re.IGNORECASE,
)
_VAGUE_FUNDING_RE = re.compile(
    r"\b(?:scholarships?|bursaries|grants?|funding|financial support|travel support|stipends?|waivers?)\s+"
    r"(?:may|might|could)\s+be\s+(?:available|offered|provided)\b",
    re.IGNORECASE,
)
_ACCEPTED_ONLY_RE = re.compile(
    r"\b(?:only\s+(?:for|available to)|restricted to|for)\s+(?:already\s+)?"
    r"(?:accepted|selected|invited|admitted)\s+(?:applicants?|participants?|students?)\b|"
    r"\b(?:accepted|selected|invited|admitted)\s+(?:applicants?|participants?|students?)\s+only\b",
    re.IGNORECASE,
)
_TARGET_PATTERNS = (
    ("PhD", re.compile(r"\b(phd|doctoral)\b", re.IGNORECASE)),
    ("MSc", re.compile(r"\b(master|msc)\b", re.IGNORECASE)),
    ("postdoc", re.compile(r"\b(postdoc|post-doctoral|postdoctoral)\b", re.IGNORECASE)),
    ("early-career", re.compile(r"\b(early[- ]career|junior researcher)\b", re.IGNORECASE)),
)


def merge_ai_for_homepage(
    candidates: Sequence[Candidate],
    ai_items: Sequence[dict[str, Any]] | None,
    profile: dict[str, Any] | None,
) -> list[Candidate]:
    """Return display candidates enriched by evidence-validated AI output.

    The input candidates are never mutated. AI values only fill unresolved
    fields, and field-specific validation warnings prevent risky values from
    affecting qualification. Unmatched opportunity pages may become new leads.
    """
    cloned = [copy.deepcopy(candidate) for candidate in candidates]
    if not ai_items or not profile:
        return cloned

    owners = document_owners(cloned)
    new_candidates: list[Candidate] = []
    for item in _best_items_by_page(ai_items):
        doc = document_key(str(item.get("page_url", "")))
        discovery = is_discovery_item(item)
        key = discovery, doc
        if key in owners:
            matched = owners[key]
            # No row-specific locator accompanies a page-level extraction.
            # Never pick a catalogue row by order, or mint another copy.
            if matched is not None and not matched.discovery_verified and not is_discovery_track(matched):
                _enrich_candidate(matched, item, profile)
            continue
        if (not discovery, doc) in owners:
            continue
        candidate = _candidate_from_ai(item, profile)
        if candidate is not None:
            new_candidates.append(candidate)

    for candidate in [*cloned, *new_candidates]:
        apply_hard_filters(candidate, profile)
    return rank_candidates([*cloned, *new_candidates], profile=profile)


def _best_items_by_page(items: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    best: dict[tuple[bool, str], dict[str, Any]] = {}
    for item in items:
        page_url = document_key(str(item.get("page_url", "")))
        if not page_url:
            continue
        key = is_discovery_item(item), page_url
        current = best.get(key)
        if current is None or _item_quality(item) > _item_quality(current):
            best[key] = item
    return list(best.values())


def _item_quality(item: dict[str, Any]) -> tuple[int, int, float]:
    confidence = {"high": 3, "medium": 2, "low": 1}.get(str(item.get("validated_confidence", "low")), 0)
    warnings = _warnings(item)
    return confidence, -len(warnings), float(item.get("semantic_score_max") or 0.0)


def _enrich_candidate(candidate: Candidate, item: dict[str, Any], profile: dict[str, Any]) -> None:
    source = str(item.get("page_url") or candidate.source_url).strip()
    linked = linked_date_sources(candidate)
    protected = supplement_sources(candidate)
    if protected and document_key(source) != document_key(candidate.source_url):
        # A Dates/FAQ page owns individual excerpts, never the whole record.
        return
    if linked and "deadline" not in protected and document_key(source) != document_key(linked["deadline"]):
        # The overview authenticates the edition and dates. Its advisory
        # fields cannot override the application page's fees or funding.
        return

    location = _trusted_text(item, "location")
    if location and candidate.location.strip().lower() in {"", "uncertain", "europe", "continental europe", "global"}:
        candidate.location = sanitize_location(location, fallback=location)
        record_origin(candidate, "location", source)

    mode = _trusted_text(item, "mode").lower()
    if candidate.mode == "uncertain" and mode in {"in-person", "hybrid", "online"}:
        candidate.mode = mode
        candidate.mode_evidence = _evidence(item, "mode")
        record_origin(candidate, "mode", source)

    if "duration" not in protected:
        _fill_dates(candidate, item, source)

    deadline_type = _trusted_text(item, "application_deadline_type").lower()
    access_evidence = _joined_evidence(
        item,
        ("application_deadline", "application_deadline_type", "registration_status", "eligibility", "other_deadlines"),
    )
    accepted_only_registration = deadline_type == "registration" and bool(_ACCEPTED_ONLY_RE.search(access_evidence))
    deadline = None if accepted_only_registration else _trusted_date(item, "application_deadline")
    status = _trusted_status(item)
    if accepted_only_registration and status == "open":
        status = "uncertain"
    if ("deadline" not in protected and candidate.deadline_status != "closed"
            and deadline is not None and candidate.deadline is None):
        candidate.deadline = deadline
        candidate.deadline_evidence = _evidence(item, "application_deadline")
        record_origin(candidate, "deadline", source)
    confirmed_application_period = (
        candidate.application_opens is not None
        and candidate.deadline is not None
        and bool(candidate.opening_evidence.strip())
        and candidate.application_opens <= candidate.deadline
        and candidate.deadline >= current_date(date.today)
        and candidate.deadline_status in {"open", "not_open"}
    )
    if status == "closed" and _onsite_closed_in_evidence(item):
        candidate.deadline_status = "closed"
    elif status in {"closed", "not_open"} and not confirmed_application_period:
        candidate.deadline_status = status
    elif candidate.deadline is not None and candidate.deadline < current_date(date.today):
        candidate.deadline_status = "closed"
    elif candidate.deadline_status == "uncertain" and status == "open" and candidate.deadline is not None:
        candidate.deadline_status = "open"

    ai_fee_display, ai_fee_eur = _trusted_participant_fee(item, profile)
    false_zero_contradiction = candidate.fee_eur == 0 and ai_fee_eur is not None and ai_fee_eur > 0
    # A missing conversion can also mean multiple unresolved participant tiers.
    # In that case, a single price must not replace the actual fee terms.
    missing_fee = candidate.fee_eur is None and candidate.fee.strip().lower() in _UNKNOWN | {"tba", "tbd"}
    if "fee" not in protected and ai_fee_display and (missing_fee or false_zero_contradiction):
        candidate.fee = ai_fee_display
        candidate.fee_eur = ai_fee_eur
        candidate.fee_evidence = _evidence(item, "fee")
        record_origin(candidate, "fee", source)

    funding = _trusted_text(item, "funding")
    if (
        funding
        and "funding" not in protected
        and candidate.funding_available is None
        and not participant_travel_costs(candidate)
        and _FUNDING_RE.search(funding)
        and not _VAGUE_FUNDING_RE.search(funding)
    ):
        candidate.funding_available = True
        candidate.funding_type = _funding_types(funding)
        candidate.funding_evidence = _evidence(item, "funding")
        record_origin(candidate, "funding", source)

    topics = _topic_keywords(item, profile)
    if topics:
        _merge_topic_evidence(candidate, item, profile)

    eligibility = _trusted_text(item, "eligibility")
    if "eligibility" not in protected and eligibility and not candidate.eligibility:
        candidate.eligibility = eligibility
        candidate.target_level = _target_level(eligibility)
        record_origin(candidate, "eligibility", source)

    application_url = safe_external_url(_trusted_text(item, "application_url"))
    existing = safe_external_url(candidate.application_link)
    # A quoted application route can deliberately point to the instructions
    # for several mandatory submissions. One form cannot replace those steps.
    fallback = not existing or document_key(existing) == document_key(candidate.source_url)
    if (fallback and not protected and not linked and not candidate.evidence_excerpts.get("application_link")
            and application_url and application_url != existing):
        candidate.application_link = application_url
        record_origin(candidate, "application_link", source)

    summary = _trusted_text(item, "chinese_summary")
    if summary and not candidate.summary:
        candidate.summary = summary
        record_origin(candidate, "summary", source)
    candidate.extraction_confidence = max(candidate.extraction_confidence, _confidence_number(item))


def _fill_dates(candidate: Candidate, item: dict[str, Any], source: str) -> None:
    if candidate.flexible_research_dates or candidate.sessions or (candidate.start_date and candidate.end_date):
        return
    start = _trusted_date(item, "start_date")
    end = _trusted_date(item, "end_date")
    if (start and candidate.start_date and start != candidate.start_date) or (
        end and candidate.end_date and end != candidate.end_date
    ):
        return
    first, last = candidate.start_date or start, candidate.end_date or end
    if first and last and first > last:
        return
    if not candidate.start_date and start:
        candidate.start_date = start
        record_origin(candidate, "start_date", source)
    if not candidate.end_date and end:
        candidate.end_date = end
        record_origin(candidate, "end_date", source)
    if start and end:
        candidate.duration_days = (end - start).days + 1
        candidate.duration_evidence = _joined_evidence(item, ("start_date", "end_date"))
        record_origin(candidate, "duration", source)


def _candidate_from_ai(item: dict[str, Any], profile: dict[str, Any]) -> Candidate | None:
    warnings = _warnings(item)
    if warnings & _FATAL_NEW_ITEM_WARNINGS:
        return None
    extraction = _extraction(item)
    page_type = _field_text(extraction, "page_type").lower()
    event_type = _trusted_text(item, "event_type")
    if page_type in {"fees", "funding", "index", "other"}:
        return None
    # Old cached schemas did not classify page type and commonly mistook fee,
    # scholarship, and listing pages for standalone schools. They may enrich an
    # exact URL match, but only an explicitly classified current-schema page can
    # create a new homepage opportunity.
    if page_type not in {"opportunity", "application"}:
        return None
    if not event_type:
        return None

    title = _trusted_text(item, "title") or clean_space(str(item.get("page_title", "")))
    if not title or title.lower() in _UNKNOWN:
        return None
    page_url = str(item.get("page_url", "")).strip()
    if not page_url:
        return None

    status = _trusted_status(item)
    deadline = _trusted_date(item, "application_deadline")
    if status == "closed" or (deadline is not None and deadline < current_date(date.today)):
        return None
    start = _trusted_date(item, "start_date")
    end = _trusted_date(item, "end_date")
    if start is not None and start < current_date(date.today):
        return None
    duration = max((end - start).days + 1, 1) if start is not None and end is not None else None
    location = _trusted_text(item, "location") or "uncertain"
    mode = _trusted_text(item, "mode").lower()
    if mode not in {"in-person", "hybrid", "online"}:
        mode = "uncertain"

    fee_display, fee_eur = _trusted_participant_fee(item, profile)
    funding = _trusted_text(item, "funding")
    funding_available = True if funding and _FUNDING_RE.search(funding) and not _VAGUE_FUNDING_RE.search(funding) else None
    eligibility = _trusted_text(item, "eligibility")
    application_url = _trusted_text(item, "application_url")
    if not application_url.startswith(("https://", "http://")):
        application_url = page_url
    topics = _topic_keywords(item, profile)
    summary = _trusted_text(item, "chinese_summary")

    candidate = Candidate(
        title=title,
        type=event_type,
        organizer=clean_space(str(item.get("source_name", ""))) or "Official source",
        source_layer="discovery" if is_discovery_item(item) else "AI",
        region_priority="global",
        location=sanitize_location(location, fallback=location),
        mode=mode,
        start_date=start,
        end_date=end,
        duration_days=duration,
        deadline=deadline,
        deadline_status=status if status == "not_open" or deadline is not None else "uncertain",
        funding_available=funding_available,
        funding_type=_funding_types(funding) if funding_available else [],
        funding_evidence=_evidence(item, "funding") if funding_available else "",
        topic_keywords=topics,
        eligibility=eligibility,
        target_level=_target_level(eligibility),
        fee=fee_display,
        fee_eur=fee_eur,
        application_link=application_url,
        source_url=page_url,
        summary=summary,
        recommendation_reason="",
        risk_points="AI-assisted extraction; verify all details on the official page.",
        deadline_evidence=_evidence(item, "application_deadline"),
        duration_evidence=_joined_evidence(item, ("start_date", "end_date")),
        fee_evidence=_evidence(item, "fee") if fee_display else "",
        mode_evidence=_evidence(item, "mode"),
        extraction_confidence=_confidence_number(item),
    )
    _merge_topic_evidence(candidate, item, profile)
    return apply_hard_filters(candidate, profile)


def _trusted_participant_fee(item: dict[str, Any], profile: dict) -> tuple[str, float | None]:
    fee = _trusted_text(item, "fee")
    # An amount alone does not prove a charge. Check the source as well as
    # the model value in case only a bare number survived the extraction.
    if not fee or fee_conflicts_with_evidence(fee, _evidence(item, "fee")):
        return "", None
    return fee, None if _has_warning(item, "fee_tiers_incomplete") else _fee_to_eur(fee, profile)


def _onsite_closed_in_evidence(item: dict[str, Any]) -> bool:
    return any(
        onsite_registration_closed(_evidence(item, field))
        for field in ("application_deadline", "registration_status", "mode")
        if _trusted_text(item, field)
    )


def _trusted_status(item: dict[str, Any]) -> str:
    if _onsite_closed_in_evidence(item):
        return "closed"
    status = _trusted_text(item, "registration_status").lower()
    if status == "not_yet_open":
        return "not_open"
    if status in {"open", "closed", "not_open"}:
        return status
    deadline = _trusted_date(item, "application_deadline")
    if deadline is not None:
        return "open" if deadline >= current_date(date.today) else "closed"
    return "uncertain"


def _trusted_date(item: dict[str, Any], field: str) -> date | None:
    value = _trusted_text(item, field)
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _trusted_text(item: dict[str, Any], field: str) -> str:
    extraction = _extraction(item)
    value = _field_text(extraction, field)
    if not value or not _evidence(item, field) or _field_is_blocked(item, field):
        return ""
    return value


def _field_is_blocked(item: dict[str, Any], field: str) -> bool:
    warnings = _warnings(item)
    prefixes = (
        f"missing_evidence_id:{field}",
        f"evidence_id_not_found:{field}",
        f"{field}_value_not_in_evidence",
    )
    if any(any(warning.startswith(prefix) for prefix in prefixes) for warning in warnings):
        return True
    specific = {
        "application_deadline": {"deadline_context_weak", "non_application_deadline_risk"},
        "fee": {"fee_context_weak", "fee_value_not_in_evidence"},
        "funding": {"funding_context_weak"},
        "location": {"location_context_weak"},
        "eligibility": {"eligibility_context_weak"},
    }
    return bool(warnings & specific.get(field, set()))


def _extraction(item: dict[str, Any]) -> dict[str, Any]:
    value = item.get("llm_extraction")
    return value if isinstance(value, dict) else {}


def _raw_value(entry: Any) -> Any:
    return entry.get("value") if isinstance(entry, dict) else entry


def _field_text(extraction: dict[str, Any], field: str) -> str:
    value = _raw_value(extraction.get(field))
    if isinstance(value, (dict, list)):
        text = _compact_value(value)
    else:
        text = clean_space(str(value or ""))
    return "" if text.lower() in _UNKNOWN else text


def _compact_value(value: Any) -> str:
    if isinstance(value, list):
        return "; ".join(_compact_value(item) for item in value if _compact_value(item))
    if isinstance(value, dict):
        parts = []
        for key, item in value.items():
            compact = _compact_value(item)
            if compact:
                parts.append(f"{key}: {compact}")
        return "; ".join(parts)
    return clean_space(str(value or ""))


def _evidence(item: dict[str, Any], field: str) -> str:
    entry = _extraction(item).get(field)
    if not isinstance(entry, dict):
        return ""
    texts = entry.get("resolved_evidence_texts")
    if not isinstance(texts, list):
        return ""
    return clean_space(" ".join(str(text) for text in texts if text))[:1200]


def _joined_evidence(item: dict[str, Any], fields: Sequence[str]) -> str:
    return clean_space(" ".join(_evidence(item, field) for field in fields if _evidence(item, field)))[:1200]


def _warnings(item: dict[str, Any]) -> set[str]:
    values = item.get("validation_warnings", [])
    warnings = {str(value) for value in values} if isinstance(values, list) else set()
    extraction_warnings = _extraction(item).get("warnings", [])
    if isinstance(extraction_warnings, list):
        warnings.update(str(value) for value in extraction_warnings)
    return warnings


def _has_warning(item: dict[str, Any], warning: str) -> bool:
    return warning in _warnings(item)


def _topic_keywords(item: dict[str, Any], profile: dict[str, Any]) -> list[str]:
    # Model-written summaries and bare topic values are not source evidence.
    # Reuse the deterministic context gate on evidence-resolved fields only.
    evidence = ' '.join(_evidence(item, field) for field in ('title', 'topics') if _trusted_text(item, field))
    classification = classify_topics(_trusted_text(item, 'title'), evidence, profile.get('preferred_topics', []))
    return classification.primary + classification.secondary


def _merge_topic_evidence(candidate: Candidate, item: dict[str, Any], profile: dict[str, Any]) -> None:
    # A collector can scope topics to the official overview. Lecture titles
    # elsewhere in a long syllabus must not replace that classification.
    if candidate.topic_evidence and candidate.evidence_sources.get("topic_evidence"):
        return
    evidence = ' '.join(_evidence(item, field) for field in ('title', 'topics') if _trusted_text(item, field))
    if not evidence:
        return
    classification = classify_topics(candidate.title, ' '.join([*candidate.topic_evidence.values(), evidence]), profile.get('preferred_topics', []))
    # Legacy snapshots may have no topic provenance. Keep those existing tags,
    # but never let an ungrounded AI tag enter via a generated summary.
    legacy = [topic for topic in candidate.topic_keywords if topic not in candidate.topic_evidence]
    candidate.primary_topics = list(dict.fromkeys([*classification.primary,
        *(topic for topic in legacy if topic not in candidate.secondary_topics and topic not in classification.secondary)]))
    candidate.secondary_topics = classification.secondary
    candidate.topic_evidence = classification.evidence
    candidate.topic_keywords = list(dict.fromkeys([*classification.primary, *classification.secondary, *legacy]))


def _funding_types(text: str) -> list[str]:
    lowered = text.lower()
    labels = [
        label
        for label in ("travel grant", "scholarship", "bursary", "stipend", "tuition waiver", "financial support")
        if label in lowered
    ]
    return labels or ["funding available"]


def _target_level(text: str) -> str:
    levels = [label for label, pattern in _TARGET_PATTERNS if pattern.search(text)]
    return ", ".join(levels) if levels else "uncertain"


def _confidence_number(item: dict[str, Any]) -> float:
    return {"high": 0.9, "medium": 0.65, "low": 0.35}.get(str(item.get("validated_confidence", "low")), 0.0)
