"""Keep a programme's standard price distinct from affiliation rates and instalments."""
from __future__ import annotations

import re

from .models import Candidate


_AMOUNT = r"[1-9]\d{0,4}"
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
