"""One projection for application decisions on the edition, guide and comparison pages."""
from __future__ import annotations

from dataclasses import dataclass
import re

from .application_board import board_notes
from .application_conditions import ApplicationConditions, active_call, application_conditions, same_host_source
from .application_fees import fee_note, registration_window
from .application_pay import package_items, payment_note
from .application_requirements import requirements
from .application_support import ExpenseNote, current_award, labelled_support, matching_support
from .application_travel import travel_note
from .detail_content import reviewed_notes
from .decision_notes import automatic_notes
from .nomination_instructions import nomination_instructions
from .financial_normalization import financial_terms, stipend_and_travel_cap
from .funding_edition import funding_evidence_problem
from .models import Candidate
from .residential_costs import shared_airfare
from .site_evidence import _official_evidence, eligibility_source_url


_LABELS = {
    "places": ("Places and quotas", "本届名额"),
    "selection": ("Selection criteria", "选拔要求"),
    "history": ("Past cohorts", "往届情况"),
    "cost": ("Budget notes", "自付与报销"),
    "access": ("Who can apply", "申请范围"),
    "study": ("Age and enrolment", "年龄与学籍"),
    "aid": ("Funding eligibility", "资助资格"),
    "english": ("English", "英语说明"),
    "documents": ("Forms and documents", "申请材料与表格"),
    "references": ("References", "推荐要求"),
    "fee": ("Listed fee", "项目收费"),
    "pay": ("Stipend or pay", "津贴与报酬"),
    "accommodation": ("Accommodation", "住宿"),
    "meals": ("Meals", "餐食"),
    "travel": ("Travel", "差旅"),
}
_BENEFITS = {
    "included": ("Included in the fee", "费用已含"),
    "included_except_weekends": ("Included on weekdays only", "费用仅含工作日，周末自理"),
    "lunch_included": ("Lunch included", "含午餐"),
    "conditional": ("Subject to conditions, check eligibility", "有条件支持，需核对资格"),
    "not_covered": ("At your own expense", "自理"),
    "offered": ("Travel support, check eligible routes and limits", "有差旅支持，需核对适用路线及上限"),
    "covered": ("Support provided, check what is covered", "提供支持，需核对覆盖范围"),
}


_TRAVEL_LIMIT = re.compile(
    r"\btravel (?:allowance|support|grant) (?:of |is |\()?up ?to (?:the amount of )?"
    r"(?P<amount>[$£€][1-9]\d{0,4}(?:,\d{3})?)(?:\)| is also provided\.| to and from the program|[.;]|$)", re.I,
)


def _travel(candidate: Candidate, quote: str) -> tuple[str, str]:
    """Quote only a single, unambiguous travel cap. Keep split airfare/mileage plans on the source."""
    _, cap = stipend_and_travel_cap(candidate)
    if not cap and (match := _TRAVEL_LIMIT.search(quote)):
        if len(re.findall(r"\bup ?to\b", quote, re.I)) == 1 and not re.search(
            r"\b(?:per|each|within|only|domestic|international travel|except|excluding|or)\b|[$£€]|^\d",
            quote[match.end():], re.I,
        ):
            cap = match["amount"]
    if cap and cap in quote:
        return f"Up to {cap}", f"最高 {cap}"
    if re.search(r"\bat least partial reimbursement of travel costs\b", quote, re.I):
        return "At least partial reimbursement", "至少报销部分差旅费"
    return _BENEFITS["offered"]


@dataclass(frozen=True)
class ApplicationChecklist:
    rows: list[dict[str, str]]
    benefits: list[str]

    @property
    def checks(self) -> list[str]:
        return [item["key"] for item in self.rows if item["key"] in CHECK_KEYS]


CHECK_KEYS = ("study", "aid", "english", "documents", "references")


def application_brief(
    candidate: Candidate, evidence: dict | None = None, *, conditions: ApplicationConditions | None = None,
) -> list[dict[str, str]]:
    return application_checklist(candidate, evidence, conditions=conditions).rows


def application_checklist(
    candidate: Candidate, evidence: dict | None = None, *, conditions: ApplicationConditions | None = None,
) -> ApplicationChecklist:
    """Derive search facets and bilingual notes from the same official excerpts."""
    if not active_call(candidate):
        return ApplicationChecklist([], labelled_support(candidate))
    if evidence is None:
        evidence = _official_evidence(candidate)
    conditions = conditions or application_conditions(candidate, evidence)
    eligibility = conditions.eligibility_url or eligibility_source_url(candidate)
    rows = []

    def add(key: str, text: tuple[str, str], url: str) -> None:
        rows.append({"key": key, "en": text[0], "zh": text[1], "url": url})

    if access := conditions.access_note:
        add("access", access, conditions.scope_url or eligibility)
    if conditions.study:
        add("study", conditions.study, conditions.study_url or eligibility)
    if conditions.aid:
        en, zh, source = conditions.aid
        add("aid", (en, zh), source)
    rows.extend(requirements(candidate, evidence, eligibility))
    notes = reviewed_notes(candidate)
    for key, note in automatic_notes(candidate, evidence).items():
        notes.setdefault(key, note)
    if nomination := nomination_instructions(candidate):
        notes["documents"] = nomination
    for key in ("places", "selection", "history", "documents", "references"):
        if key in notes and not any(row["key"] == key for row in rows):
            en, zh, source = notes[key]
            add(key, (en, zh), source)

    terms = financial_terms(candidate)
    fee = evidence.get("fee", {}).get("url", "")
    funding = evidence.get("funding", {}).get("url", "")
    if same_host_source(candidate, fee) and (amount := fee_note(candidate, terms, evidence["fee"]["text"])):
        add("fee", amount, fee)
    elif amount := registration_window(candidate, evidence):
        add("fee", amount, fee)
    benefits = {}
    verified = False
    if same_host_source(candidate, funding) and not funding_evidence_problem(candidate):
        quote = evidence["funding"]["text"]
        if quote and quote == candidate.funding_evidence.strip() and not candidate.source_conflicts:
            verified = current_award(candidate, quote, terms)
            benefits = board_notes(candidate, quote)
            if (verified and (split := shared_airfare(candidate))
                    and evidence.get("funding_scope", {}).get("url") == funding
                    and evidence["funding_scope"].get("text") == candidate.funding_scope):
                benefits["travel"] = (
                    f"Round-trip flights from your place of study to Japan at actual cost up to {split.cap} · "
                    "Travel insurance included · You pay any excess and domestic travel",
                    f"就学地与日本间的往返机票按实报销，最高 {split.cap} · 含旅行保险 · 超额部分和境内交通自理",
                )
                benefits["accommodation"] = ExpenseNote(
                    f"Guest house about {split.room} per person for {split.nights} nights · "
                    "You pay for lodging, living and incidental expenses",
                    f"招待所每人 {split.nights} 晚约 {split.room} · 住宿、生活费和杂费自理",
                )
            if pay := payment_note(candidate):
                add("pay", pay, funding)
                benefits.update(package_items(candidate, quote))
            if terms.travel_support != "conflicting" and (travel := travel_note(
                candidate, quote, separate_aid=bool(conditions.aid and conditions.aid[2] == funding),
            )):
                benefits["travel"] = travel
    for key, value in (("accommodation", terms.accommodation), ("meals", terms.meals),
                       ("travel", terms.travel_support)):
        if key in benefits:
            add(key, benefits[key], funding)
            continue
        if value not in _BENEFITS:
            continue
        # Package inclusions are fee terms. A grant, even if conditional, needs funding evidence.
        from_fee = "included" in value or (
            value == "not_covered" and (not funding or "travel costs are the participants" in candidate.fee.lower())
        )
        if value == "lunch_included" and "lunch" in candidate.funding_evidence.lower():
            from_fee = False
        url = fee if from_fee else funding
        if same_host_source(candidate, url):
            note = _BENEFITS[value]
            if key == "travel" and value == "offered":
                note = _travel(candidate, evidence["funding"]["text"])
            elif key == "accommodation" and value == "covered":
                quote = evidence["funding"]["text"]
                if re.search(r"\breimbursed by [\w -]+, contingent upon attendance\b", quote, re.I):
                    note = ("Reimbursement requires attendance", "实际出席后方可报销住宿费")
                elif re.search(r"\b(?:free housing|(?:accommodation|housing) (?:is |will be )?provided "
                               r"(?:free[- ]of[- ](?:charge|cost)|at no cost))\b", quote, re.I):
                    note = ("Free accommodation provided", "提供免费住宿")
            add(key, note, url)
    if "cost" in notes:
        en, zh, source = notes["cost"]
        add("cost", (en, zh), source)
    for item in rows:
        if (item["key"] == "meals" and "meal_credit" in notes and verified
                and "meals" in benefits and not isinstance(benefits["meals"], ExpenseNote)
                and terms.support_status == "offered" and terms.meals in {"covered", "unknown"}):
            item["en"], item["zh"], item["url"] = notes["meal_credit"]
        item["label"], item["label_zh"] = _LABELS[item["key"]]
    return ApplicationChecklist(rows, matching_support(candidate, terms, benefits, verified=verified))
