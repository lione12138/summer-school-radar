"""Keep a programme's standard price distinct from affiliation rates and instalments."""
from __future__ import annotations

import re

from .models import Candidate


_AMOUNT = r"[1-9]\d{0,4}"
STUDENT_BURSARY = "No cost to students and travel bursaries available"
_SCHOOL = r"[\w ’'-]{2,70} \([A-Za-z -]{2,40}\)"
PARTNER_EXEMPTION = re.compile(
    r"Registration is free for students from the following participating universities: "
    rf"(?P<schools>{_SCHOOL}(?:, {_SCHOOL}){{0,7}} and (?:the )?{_SCHOOL})\. "
    rf"The registration fee for students from universities other than the listed above is € ?(?P<normal>{_AMOUNT})\. "
    r"The registration fee includes ?: [^.;]{2,68}, lunches, [^.;]{3,85}\. Please note that the costs associated with travel "
    r"and accommodation are not included in the registration fee and should be covered by the participants themselves\b"
)
_FEES = re.compile(
    rf"Normal fees for attending the Programme run into €(?P<normal>{_AMOUNT})/person\. "
    rf"For (?P<a>[A-Z]{{2,10}}) students only the fees run into €(?P<first>{_AMOUNT})/person\. "
    rf"For (?P<b>[A-Z]{{2,10}}) students only the fees run into €(?P<second>{_AMOUNT})/person\. "
    r"All fees are payable until (?P<due>[A-Z][a-z]+ \d{1,2}, 20\d\d) ?\. "
    r"Payments will be completed in 2 instalments: "
    rf"1 advance payment of €(?P<advance>{_AMOUNT}), upon registration\. "
    rf"1 payoff payment of €(?P<balance>{_AMOUNT}) \(€(?P<one>{_AMOUNT}) for (?P=a) students, "
    rf"€?(?P<two>{_AMOUNT}) for (?P=b) students\), no later than the application deadline\. "
    r"Fees include: Welcome cocktail Course attendance Coffee break Lunches at "
    r"(?P<host>[A-Z]{2,10}) [–-] (?P<city>[A-Z][\w -]{1,55}) Campus\b"
)


def verified_tariff(quote: str) -> re.Match | None:
    rates = _FEES.fullmatch(quote)
    if not rates or rates["a"] == rates["b"] or rates["host"] not in (rates["a"], rates["b"]):
        return None
    for key, balance in (("normal", "balance"), ("first", "one"), ("second", "two")):
        if int(rates[key]) != int(rates["advance"]) + int(rates[balance]):
            return None
    if max(int(rates["first"]), int(rates["second"])) >= int(rates["normal"]):
        return None
    return rates


def affiliate_prices(candidate: Candidate) -> tuple[str, str] | None:
    if (not candidate.funding_available and not candidate.funding_scope and not candidate.funding_evidence
            and (rates := PARTNER_EXEMPTION.fullmatch(candidate.fee_evidence))):
        normal = "€" + rates["normal"]
        if candidate.fee != normal or candidate.fee_eur != int(rates["normal"]):
            return None
        universities = re.sub(r" \([A-Za-z -]+\)", "", rates["schools"])
        schools = re.split(r", | and (?:the )?", universities)
        return (
            f"Registration {normal} · Free for students at {universities} · Travel and lodging at your expense",
            f"注册费 {normal} · {'、'.join(schools)} 的学生免注册费 · 差旅和住宿自理",
        )
    if (candidate.funding_available is True or candidate.funding_evidence or candidate.funding_scope
            or not (rates := verified_tariff(candidate.fee_evidence))
            or candidate.fee != "€" + rates["normal"] or candidate.fee_eur != int(rates["normal"])):
        return None
    # The school names a payment date and also requires the balance by the
    # application deadline. Do not present the later date as an extension.
    excursion = bool(re.search(r"\bExcursion to [^*]{2,90} \* \* Own cost\b", candidate.mode_evidence))
    return (
        f"Standard {candidate.fee} · {rates['a']} students €{rates['first']} · {rates['b']} students €{rates['second']} "
        f"· Includes €{rates['advance']} advance and lunches"
        + (" · Excursion at your expense" if excursion else "") + " · Confirm balance deadline",
        f"常规费用 {candidate.fee} · {rates['a']} 学生 €{rates['first']} · {rates['b']} 学生 €{rates['second']} "
        f"· 含 €{rates['advance']} 预付款及午餐"
        + (" · 校外考察自费" if excursion else "") + " · 尾款截止日需向主办方确认",
    )
