from __future__ import annotations

import re
from datetime import date
from urllib.parse import urlsplit

from .run_date import current_date
from .models import Candidate
from .financial_normalization import fee_options, financial_terms, recommendation_funding
from .funding_edition import funding_evidence_problem
from .urls import safe_external_url
from .utils import DISPLAY_MIN_DURATION_DAYS, is_too_short
from .discovery_filter import _AGGREGATOR_HOSTS, _host_matches


DIRECTORY_MAX_TOTAL_FEE_EUR = 1500
DIRECTORY_MAX_FEE_EUR_PER_DAY = 150

GENERIC_FOUND_TITLES = {
    "about the practical course",
    "featured",
    "featured posts",
    "application process",
    "application",
    "apply",
    "useful information",
    "tuition fees, scholarships and financial support",
    "tuition fees",
    "scholarships & awards",
    "key dates & application",
    "talk to us",
    "search form",
    "course funding",
}

_GENERIC_TITLE_RE = re.compile(
    r"^(?:calls? for (?:(?:summer|winter|training) school )?(?:proposals?|abstracts?|papers?)|"
    r"deadline for application|application deadline|registration deadline|"
    r"meet the lecturers?|welcome to .+ website|important dates|key dates|"
    r"fees? and funding|funding and fees?)\b",
    flags=re.IGNORECASE,
)


def is_public_candidate(candidate: Candidate) -> bool:
    from .programme_scope import excluded_semester
    if excluded_semester(candidate.title):
        return False
    if candidate.source_conflicts or _aggregator_source(candidate):
        return False
    if candidate.source_layer == "discovery" and candidate.discovery_verified is not True:
        return False
    if candidate.source_layer == "discovery":
        if not candidate.start_date or not candidate.end_date or not candidate.deadline:
            return False
        if candidate.end_date < candidate.start_date or candidate.deadline > candidate.status_reference_start:
            return False
        if candidate.fee_eur is not None and not candidate.fee_evidence.strip():
            return False
    if candidate.is_past or candidate.is_online_only:
        return False
    if not has_meaningful_title(candidate.title):
        return False
    if candidate.duration_days is not None and is_too_short(candidate.duration_days):
        return False
    # Public output is deliberately fail-closed. Unresolved candidates remain
    # available in scanner snapshots and audit reports, but the user-facing
    # site must contain only actionable records that passed every deterministic
    # deadline, duration, mode, topic, and link-safety gate. Recommendation
    # affordability is intentionally handled by the separate public tier below.
    if candidate.failed_hard_conditions:
        return False
    if candidate.deadline_status != "open" or not (candidate.deadline or candidate.deadline_evidence.strip()):
        return False
    if candidate.duration_days is None or candidate.mode not in {"in-person", "hybrid"}:
        return False
    # A directory card must state either a concrete participant benefit or a
    # confirmed fee. Records with wholly unknown financial access stay in the
    # private review queue instead of displaying a vague warning.
    explicit_funding = candidate.funding_available is True and bool(candidate.funding_evidence.strip())
    if not explicit_funding and candidate.fee_eur is None:
        return False
    if not safe_external_url(candidate.application_link):
        return False
    return True


def is_high_quality(candidate: Candidate) -> bool:
    """Compatibility name for the verified self-funded directory tier."""
    return is_verified_self_funded(candidate)


def is_verified_self_funded(candidate: Candidate) -> bool:
    if candidate.fully_qualified or not is_public_candidate(candidate):
        return False
    if recommendation_funding(candidate) or candidate.fee_eur is None:
        return False
    if candidate.financial_access_status != "self-funded":
        return False
    if candidate.fee_eur > DIRECTORY_MAX_TOTAL_FEE_EUR:
        return False
    return fee_per_day(candidate) <= DIRECTORY_MAX_FEE_EUR_PER_DAY


def is_found_opportunity(candidate: Candidate) -> bool:
    """A safe current official listing without a financial recommendation.

    This tier broadens the useful directory without allowing known expensive
    courses to bypass the self-funded affordability ceiling. It is deliberately
    excluded from recommendation counts and RSS.
    """
    from .programme_scope import excluded_semester
    if excluded_semester(candidate.title):
        return False
    if candidate.source_conflicts or _aggregator_source(candidate) or candidate.fully_qualified or is_verified_self_funded(candidate):
        return False
    if candidate.is_past or candidate.is_online_only:
        return False
    if candidate.source_layer not in {"1", "1.5"}:
        return False
    if not has_meaningful_title(candidate.title) or candidate.failed_hard_conditions:
        return False
    if candidate.deadline_status != "open" or not (candidate.deadline or candidate.deadline_evidence.strip()):
        return False
    if candidate.duration_days is None or candidate.duration_days < DISPLAY_MIN_DURATION_DAYS:
        return False
    if candidate.mode not in {"in-person", "hybrid"}:
        return False
    if not safe_external_url(candidate.application_link or candidate.source_url):
        return False
    # Known paid programmes must qualify for the explicitly labelled
    # self-funded tier. The ordinary directory is for official programmes whose
    # fee/funding is not stated, not a back door for costly commercial courses.
    return (candidate.financial_access_status == "unresolved"
            and candidate.fee_eur is None and not fee_options(candidate.fee))


def is_competitive_funding_candidate(candidate: Candidate) -> bool:
    if not is_public_candidate(candidate) or financial_terms(candidate).support_status != "conditional":
        return False
    return candidate.fee_eur is None or (
        candidate.fee_eur <= DIRECTORY_MAX_TOTAL_FEE_EUR
        and fee_per_day(candidate) <= DIRECTORY_MAX_FEE_EUR_PER_DAY
    )


def public_tier(candidate: Candidate) -> str:
    """One current tier across cards, details, reports and subscriptions."""
    if financial_terms(candidate).support_status == "conditional":
        return "competitive" if is_competitive_funding_candidate(candidate) else ""
    if candidate.fully_qualified and is_public_candidate(candidate):
        return "funded" if recommendation_funding(candidate) else "low-fee"
    if is_verified_self_funded(candidate):
        return "self-funded"
    if is_found_opportunity(candidate):
        return "unresolved"
    return ""


def is_display_candidate(candidate: Candidate) -> bool:
    return bool(public_tier(candidate))


def approved_scanner_records(scanner: list[Candidate], display: list[Candidate]) -> list[Candidate]:
    """Only share the decision by edition. Never copy advisory content into RSS or reports."""
    from dataclasses import replace
    from .evidence import document_key
    from .programme_catalog import edition_identity

    def channel_key(record: Candidate):
        return (edition_identity(record), record.source_layer, document_key(record.source_url),
                document_key(record.application_link))

    allowed = {
        channel_key(c): (tier, c.deadline)
        for c in display if (tier := public_tier(c)) and tier != "unresolved"
    }
    records = []
    for raw in scanner:
        identity = channel_key(raw)
        if identity not in allowed:
            continue
        # A discovery's verified state lives only on its audited display copy.
        item = replace(raw, discovery_verified=True) if raw.source_layer == "discovery" else raw
        if (public_tier(item), item.deadline) == allowed[identity]:
            records.append(item)
    return records


def is_archive_candidate(candidate: Candidate) -> bool:
    """A verified closed-call record suitable for the recurring-programme library.

    The event itself may be upcoming, ongoing, or past; only the application is
    necessarily closed. Entries never enter current counts or RSS.
    """
    from .programme_scope import excluded_semester
    if excluded_semester(candidate.title):
        return False
    if candidate.source_conflicts or _aggregator_source(candidate) or not candidate.is_past or candidate.deadline_status == "not_open" or candidate.is_online_only:
        return False
    if not has_meaningful_title(candidate.title):
        return False
    if candidate.source_layer not in {"1", "1.5"}:
        return False
    if candidate.duration_days is None or candidate.duration_days < DISPLAY_MIN_DURATION_DAYS:
        return False
    if candidate.mode not in {"in-person", "hybrid"}:
        return False
    if candidate.start_date is None or not safe_external_url(candidate.source_url):
        return False
    # The archive intentionally accepts closed calls, but never a different cohort's benefits.
    if funding_evidence_problem(candidate):
        return False
    return candidate.funding_available is True or candidate.fee_eur is not None


def has_meaningful_title(title: str) -> bool:
    value = " ".join(title.split()).strip(" -–—:|")
    if len(value) < 8 or value.casefold() in GENERIC_FOUND_TITLES:
        return False
    return _GENERIC_TITLE_RE.search(value) is None


def _aggregator_source(candidate: Candidate) -> bool:
    host = (urlsplit(candidate.source_url).hostname or "").lower().removeprefix("www.")
    return _host_matches(host, _AGGREGATOR_HOSTS)


def fee_per_day(candidate: Candidate) -> float:
    if candidate.fee_eur is None or not candidate.duration_days:
        return float("inf")
    return candidate.fee_eur / candidate.duration_days


def is_upcoming_candidate(candidate: Candidate) -> bool:
    """A separate announced-call tier; never an open recommendation or RSS item."""
    from .programme_scope import excluded_semester
    if (excluded_semester(candidate.title) or candidate.source_conflicts
            or _aggregator_source(candidate) or candidate.is_online_only
            or candidate.deadline_status != "not_open"
            or not has_meaningful_title(candidate.title)):
        return False
    if candidate.source_layer not in {"1", "1.5"}:
        return False
    if not candidate.application_opens or candidate.application_opens <= current_date(date.today) or not candidate.opening_evidence:
        return False
    if not candidate.deadline or candidate.deadline < candidate.application_opens:
        return False
    if candidate.start_date and candidate.deadline > candidate.start_date:
        return False
    if candidate.mode not in {"in-person", "hybrid"} or not candidate.duration_days or candidate.duration_days < 4:
        return False
    if any(f != "applications are not open yet" for f in candidate.failed_hard_conditions):
        return False
    return bool(safe_external_url(candidate.source_url))
