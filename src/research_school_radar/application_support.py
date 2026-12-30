"""Map attributed award facts to directory filters, independently of publication tiers."""
from __future__ import annotations

import re
from typing import NamedTuple

from .financial_normalization import FinancialTerms
from .models import Candidate


NEED_BASED_TRAVEL = re.compile(
    r"[Ss]cholarship funding is available to people who might otherwise be unable to attend the [A-Z]{2,10}\. "
    r"Scholarship awards will be made available to help with registration and travel costs\. "
    r"Applicants may apply to be considered for one or both"
)


class ExpenseNote(NamedTuple):
    """A useful cost detail that does not establish a separate grant."""
    en: str
    zh: str


# Preserve the index keys and ordering used in saved searches.
_LABELS = {
    "salary": {"salary", "stipend", "fellowship"},
    "lodging": {"accommodation", "accommodation support", "housing", "housing support", "lodging"},
    "travel": {"travel grant", "travel support"},
    "meals": {"meals", "meal support"},
    "waiver": {"registration grant", "registration fee waiver", "fee waiver", "tuition waiver", "tuition fee waiver"},
}
SUPPORT_ROWS = {"pay": "salary", "accommodation": "lodging", "meals": "meals", "travel": "travel"}


def current_award(candidate: Candidate, quote: str, terms: FinancialTerms) -> bool:
    """Use only complete evidence for this single edition when expanding an award."""
    start, end = candidate.start_date, candidate.end_date
    return bool(
        quote and candidate.funding_available is True and not candidate.source_conflicts
        and quote == candidate.funding_evidence.strip()
        and candidate.evidence_excerpts.get("funding", quote).strip() == quote
        and not candidate.sessions and start and end and end >= start
        and (end - start).days + 1 == candidate.duration_days
        and all(int(y) == start.year for y in re.findall(r"(?<![$€£\d])\b20\d{2}\b", quote))
        and (candidate.source_layer != "discovery" or candidate.discovery_verified)
        and terms.support_status in {"offered", "conditional"}
    )


def labelled_support(candidate: Candidate) -> list[str]:
    if candidate.funding_available is not True:
        return []
    kinds = {name.casefold() for name in candidate.funding_type}
    return [key for key, labels in _LABELS.items() if kinds & labels]


def matching_support(
    candidate: Candidate, terms: FinancialTerms, notes: dict[str, tuple[str, str]], *, verified: bool,
) -> list[str]:
    """A grant can be conditional. A cost bundled into the participant fee is not aid.

    For unknown totals, a specific allowance, meal card or ticket may still be
    documented. Only the original parsed award can establish that, never a
    translated label or the existence of a row in the checklist.
    """
    if candidate.funding_available is not True:
        return []
    keys = set(labelled_support(candidate))
    for name, status in (("accommodation", terms.accommodation), ("travel", terms.travel_support),
                         ("meals", terms.meals)):
        kind = SUPPORT_ROWS[name]
        if status not in {"covered", "conditional", "offered", "unknown"} or isinstance(notes.get(name), ExpenseNote):
            keys.discard(kind)
        elif verified and (status != "unknown" or name in notes):
            keys.add(kind)
    return [key for key in _LABELS if key in keys]
