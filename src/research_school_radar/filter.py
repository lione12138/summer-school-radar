from __future__ import annotations

from datetime import date, timedelta

from .run_date import current_date
from .models import Candidate
from .financial_normalization import recommendation_funding, financial_terms
from .funding_edition import funding_evidence_problem
from .utils import DISPLAY_MIN_DURATION_DAYS


def apply_hard_filters(candidate: Candidate, profile: dict) -> Candidate:
    from .programme_scope import excluded_semester
    hard = profile.get("hard_filters", {})
    failed: list[str] = []
    recommendation_failed: list[str] = []
    if excluded_semester(candidate.title):
        failed.append("semester programme is outside research-training scope")
    if candidate.source_conflicts:
        failed.append("official source contains conflicting programme facts")

    event_start = candidate.status_reference_start
    programme_started = event_start is not None and event_start <= current_date(date.today)
    deadline_after_start = (
        candidate.deadline is not None
        and event_start is not None
        and candidate.deadline > event_start
    )

    if hard.get("require_open_deadline", True):
        if programme_started:
            candidate.deadline_status = "closed"
            failed.append("programme has already started")
        elif deadline_after_start:
            failed.append("application deadline is after programme start")
        if candidate.deadline_status == "uncertain" and candidate.deadline is None and _starts_too_soon(candidate):
            candidate.deadline_status = "closed"
        if candidate.deadline_status == "closed" and not programme_started:
            failed.append("application deadline has passed")
        elif candidate.deadline_status == "not_open":
            failed.append("applications are not open yet")
        elif candidate.deadline_status == "uncertain":
            failed.append("application deadline is uncertain")

    minimum_duration = int(hard.get("minimum_duration_days", DISPLAY_MIN_DURATION_DAYS))
    if candidate.duration_days is None:
        failed.append("duration is uncertain")
    elif candidate.duration_days < minimum_duration:
        failed.append(f"duration is below {minimum_duration} days")

    require_financial_access = hard.get("require_funding_or_low_fee", hard.get("require_funding", True))
    maximum_fee = float(profile.get("financial_access", {}).get("maximum_unfunded_fee_eur", 400))
    terms = financial_terms(candidate)
    if 'conflicting' in {terms.support_status, terms.accommodation, terms.meals, terms.travel_support}:
        failed.append('financial coverage evidence is contradictory')
    low_fee = candidate.fee_eur is not None and candidate.fee_eur <= maximum_fee and terms.fee_status != 'provisional'
    funding_problem = funding_evidence_problem(candidate)
    if funding_problem:
        failed.append(funding_problem)
    explicit_funding = not funding_problem and recommendation_funding(candidate)
    if explicit_funding:
        candidate.financial_access_status = "funded"
    elif low_fee:
        candidate.financial_access_status = "low-fee"
    elif candidate.fee_eur is not None:
        candidate.financial_access_status = "self-funded"
    else:
        candidate.financial_access_status = "unresolved"
    if require_financial_access:
        if not explicit_funding and not low_fee:
            if terms.fee_status == 'provisional':
                recommendation_failed.append('participation fee is provisional')
            elif candidate.fee_eur is not None:
                recommendation_failed.append(
                    f"fee exceeds EUR {maximum_fee:.0f} without explicit funding"
                )
            elif candidate.fee:
                recommendation_failed.append(
                    "funding is not explicit and fee equivalence is uncertain"
                )
            else:
                recommendation_failed.append("funding is not explicit and fee is uncertain")

    if not hard.get("allow_online_only", False):
        if candidate.mode == "online":
            failed.append("online-only")
        elif candidate.mode == "uncertain":
            failed.append("in-person status is uncertain")

    # Topic tags support browsing and explainability; they are not a quality
    # condition. Summa is discipline-agnostic by default, while specialised
    # deployments can opt back into a profile gate explicitly.
    if hard.get("require_topic_match", False) and not candidate.topic_keywords:
        failed.append("topic relevance is uncertain")

    candidate.failed_hard_conditions = failed
    candidate.failed_recommendation_conditions = recommendation_failed
    all_failures = [*failed, *recommendation_failed]
    candidate.risk_points = "; ".join(all_failures) if all_failures else _risk_points(candidate)
    return candidate


def _starts_too_soon(candidate: Candidate) -> bool:
    start = candidate.status_reference_start
    return start is not None and start <= current_date(date.today) + timedelta(days=15)


def _risk_points(candidate: Candidate) -> str:
    risks: list[str] = []
    if candidate.funding_type and "travel grant" not in candidate.funding_type:
        risks.append("Funding may be competitive or partial.")
    if candidate.funding_available is not True and candidate.fee_eur is not None:
        risks.append(f"No funding is explicit; fee is approximately EUR {candidate.fee_eur:.0f}.")
    elif candidate.fee:
        risks.append(f"Fee noted: {candidate.fee}.")
    return " ".join(risks) or "No major rule-based risk detected."
