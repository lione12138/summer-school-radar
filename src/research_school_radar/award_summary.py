"""Keep verified non-cash benefits alongside stipends in both card languages."""
from __future__ import annotations

import re

from .application_board import board_notes
from .application_conditions import same_host_source
from .application_pay import package_items, payment_note
from .application_support import ExpenseNote, current_award
from .application_travel import travel_note
from .evidence import evidence_url, supplement_sources
from .financial_normalization import FinancialTerms, financial_terms, stipend_and_travel_cap
from .funding_edition import funding_evidence_problem
from .models import Candidate


_STIPEND_AND_COSTS = re.compile(
    r"(?:Interns|Participants|Students|Fellows) will (?:be given|receive) a stipend(?: for the summer)?\. "
    r"(?:Housing|Accommodation) and travel expenses will be covered\.", re.I,
)


def _unpriced(candidate: Candidate, q: str, terms: FinancialTerms,
              notes: dict[str, tuple[str, str]]) -> tuple[str, str] | None:
    """Do not infer cash amounts or a full award from a waiver or a grant label."""
    if ("fee waiver" in candidate.funding_type and "a fee waiver and substantial financial assistance" in q
            and "accommodation" in notes and "travel" in notes):
        # board_notes verifies the named programme and the admitted cohort.
        return (
            "All admitted applicants receive a fee waiver plus housing and travel aid · Amounts unspecified",
            "所有录取者均获费用减免及住宿和差旅补助，补助金额未说明",
        )
    travel = notes.get("travel")
    if ("to cover accommodation and meals, as well as up to" in q and terms.accommodation == "covered"
            and terms.meals == "covered" and travel and not isinstance(travel, ExpenseNote)):
        return f"Housing and meals covered · {travel[0]}", f"项目承担食宿费 · {travel[1]}"
    if "accommodation" in notes and q.startswith("Waived fees of tuition, registration and on-campus housing"):
        return "Tuition, registration and campus housing fees waived", "免学费、注册费及校内住宿费"
    if "travel support for all participants" in q and {"accommodation", "meals"} <= notes.keys():
        return ("Participation, housing and meals covered for all participants · Travel support",
                "所有学员均免参加费用，含食宿，另有差旅支持")
    if ("stipend" in candidate.funding_type and _STIPEND_AND_COSTS.fullmatch(q)
            and terms.accommodation == "covered" and terms.travel_support == "offered"):
        return (
            "Stipend amount unspecified · Housing and travel expenses covered",
            "津贴金额未说明 · 项目承担住宿及差旅费",
        )
    if ("stipend" in candidate.funding_type and "paid summer session tuition" in q
            and {"accommodation", "meals", "travel"} <= notes.keys()):
        en, zh = notes["travel"]
        return (f"{en}, tuition, housing and campus meal allowance · Stipend amount unspecified",
                f"{zh}、学费、住宿及校内餐补 · 津贴金额未说明")
    if ("accommodation" in notes and terms.travel_support == "offered"
            and "stipend intended to cover the cost of that accommodation" in q):
        en, zh = notes["accommodation"]
        return f"Round-trip travel covered · {en}", f"承担往返差旅费 · {zh}"
    return None


def award_summary(candidate: Candidate) -> tuple[str, str] | None:
    """Only expand an award from a single complete, attributed funding excerpt."""
    q = candidate.funding_evidence.strip()
    if (not q or candidate.financial_note_zh or candidate.funding_scope.strip() not in ("", q)
            or candidate.fee or candidate.fee_eur is not None or funding_evidence_problem(candidate)):
        return None
    origin = supplement_sources(candidate).get("funding", evidence_url(candidate, "funding"))
    terms = financial_terms(candidate)
    if (not same_host_source(candidate, origin) or terms.support_status != "offered"
            or not current_award(candidate, q, terms) or stipend_and_travel_cap(candidate)[0]
            or "conflicting" in (terms.accommodation, terms.meals, terms.travel_support)):
        return None

    notes = board_notes(candidate, q)
    pay = payment_note(candidate)
    if pay:
        notes.update(package_items(candidate, q))
    if travel := travel_note(candidate, q):
        notes["travel"] = travel
    if not pay:
        return _unpriced(candidate, q, terms, notes)

    # An expense paid out of the stipend is not a second grant. Preserve the
    # original audience and caps in the checklist text instead of counting tags.
    if terms.accommodation == "covered" and "housing" not in pay[0].lower():
        notes.setdefault("accommodation", ("Housing support", "住宿支持"))
    if terms.meals == "covered" and "meals" not in pay[0].lower():
        notes.setdefault("meals", ("Meal support", "餐食支持"))
    if terms.travel_support == "offered" and "travel" not in pay[0].lower():
        notes.setdefault("travel", ("Travel support", "差旅支持"))
    parts = [pay]
    for key in ("accommodation", "meals", "travel"):
        item = notes.get(key)
        if not item or isinstance(item, ExpenseNote):
            continue
        if key == "meals" and re.search(r"\b(?:food|meals?)\b", pay[0], re.I):
            continue
        if key == "travel" and re.fullmatch(r"Up to [$€£][\d,]+", item[0]):
            item = f"Travel {item[0].lower()}", f"差旅补助{item[1]}"
        parts.append(item)
    if len(parts) == 1:
        return None
    return " · ".join(p[0] for p in parts), " · ".join(p[1] for p in parts)
