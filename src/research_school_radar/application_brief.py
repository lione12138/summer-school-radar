"""One projection for application decisions on the edition, guide and comparison pages."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from .application_access import access_flags
from .application_board import board_notes
from .application_fees import fee_note
from .application_pay import package_items, payment_note
from .application_requirements import requirements
from .application_study import study_requirements
from .application_travel import travel_note
from .evidence import document_key
from .financial_normalization import financial_terms, stipend_and_travel_cap
from .funding_edition import funding_evidence_problem
from .models import Candidate
from .site_evidence import _official_evidence, eligibility_source_url, verified_nomination_source
from .urls import safe_external_url


_LABELS = {
    "access": ("Who can apply", "申请范围"),
    "study": ("Age and enrolment", "年龄与学籍"),
    "english": ("English", "英语说明"),
    "documents": ("Documents", "申请材料"),
    "references": ("References", "推荐要求"),
    "fee": ("Listed fee", "项目收费"),
    "pay": ("Stipend or pay", "津贴与报酬"),
    "accommodation": ("Accommodation", "住宿"),
    "meals": ("Meals", "餐食"),
    "travel": ("Travel", "差旅"),
}
_ACCESS = {
    "worldwide": ("Applications welcome worldwide", "面向全球申请"),
    "nationality_priority": ("Preference by nationality or region", "部分国籍或地区的申请者优先"),
    "us_status": ("US citizenship or residency rules apply", "须符合美国公民或居留身份要求"),
    "us_enrolment": ("Enrolment at a US institution", "要求在美国院校就读"),
    "europe_enrolment": ("Enrolment at a European institution", "要求在欧洲院校就读"),
    "asia_enrolment": ("Enrolment at an Asian institution", "要求在亚洲院校就读"),
    "partner_institution": ("Check the list of participating institutions", "请核对参与院校名单"),
    "nomination": ("Nomination required", "须获得提名"),
    "non_chinese": ("Non-Chinese nationals", "面向非中国籍申请者"),
    "nationality_or_residence": ("Nationality or residency rules apply", "有国籍或居留身份要求"),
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


def _same_host_source(candidate: Candidate, url: str) -> bool:
    if not safe_external_url(url):
        return False
    parts = urlsplit(url)
    return (parts.scheme == "https" and parts.username is None and parts.port in (None, 443)
            and parts.hostname == urlsplit(candidate.source_url).hostname)


def application_brief(candidate: Candidate, evidence: dict | None = None) -> list[dict[str, str]]:
    """Only show attributable facts. An absent category has no implied answer."""
    if (candidate.deadline_status != "open" or candidate.is_past or not safe_external_url(candidate.source_url)
            or candidate.source_layer == "discovery" and not candidate.discovery_verified):
        return []
    if evidence is None:
        evidence = _official_evidence(candidate)
    eligibility = eligibility_source_url(candidate)
    rows = []

    def add(key: str, text: tuple[str, str], url: str) -> None:
        rows.append({"key": key, "en": text[0], "zh": text[1], "url": url})

    origin = candidate.evidence_sources.get("eligibility") or candidate.source_url
    if ((_same_host_source(candidate, eligibility) or verified_nomination_source(candidate, eligibility))
            and document_key(origin) == document_key(eligibility)
            and (candidate.source_layer != "discovery" or evidence.get("eligibility"))):
        flags = access_flags(candidate.eligibility)
        if flags:
            priority = sorted(flags, key=lambda key: key == "nationality_priority")
            add("access", (" · ".join(_ACCESS[k][0] for k in priority),
                           " · ".join(_ACCESS[k][1] for k in priority)), eligibility)
        if _same_host_source(candidate, eligibility) and (study := study_requirements(candidate.eligibility)):
            add("study", study, eligibility)
    rows.extend(requirements(candidate, evidence, eligibility))

    terms = financial_terms(candidate)
    fee = evidence.get("fee", {}).get("url", "")
    funding = evidence.get("funding", {}).get("url", "")
    if _same_host_source(candidate, fee) and (amount := fee_note(candidate, terms, evidence["fee"]["text"])):
        add("fee", amount, fee)
    benefits = {}
    if _same_host_source(candidate, funding) and not funding_evidence_problem(candidate):
        quote = evidence["funding"]["text"]
        if quote and quote == candidate.funding_evidence.strip() and not candidate.source_conflicts:
            benefits = board_notes(candidate, quote)
            if pay := payment_note(candidate):
                add("pay", pay, funding)
                benefits.update(package_items(candidate, quote))
            if terms.travel_support != "conflicting" and (travel := travel_note(candidate, quote)):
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
        if _same_host_source(candidate, url):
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
    for item in rows:
        item["label"], item["label_zh"] = _LABELS[item["key"]]
    return rows
