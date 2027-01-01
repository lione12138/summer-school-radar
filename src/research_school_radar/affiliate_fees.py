"""Keep a programme's standard price distinct from affiliation rates and instalments."""
from __future__ import annotations

import re
from datetime import timedelta

from .date_extraction import _MONTH_NAME, _safe_parse_date
from .models import Candidate


_AMOUNT = r"[1-9]\d{0,4}"
STUDENT_BURSARY = "No cost to students and travel bursaries available"
WEEKLY_BOARD = (" The fee covers accommodation and meals during the week, the lectures, the seminars"
                " and the cultural activities. Travel costs are the participants' responsibility.")
_REGISTRATION = re.compile(rf"Registration fee\s*: ?({_AMOUNT}) €{re.escape(WEEKLY_BOARD)}")
_GRANT = re.compile(
    r"This year again, [A-Z]{2,12} will offer several grants covering all or part of the registration fee\. "
    r"They will be awarded on the basis of scientific quality and the potential of the applications\."
)
_TWO_WINDOWS = re.compile(
    rf"Early bird until (?P<until>\d{{1,2}} {_MONTH_NAME}) [–-] (?P<early>{_AMOUNT}) Eur "
    rf"Standard fee from (?P<start>\d{{1,2}} {_MONTH_NAME}) [–-] (?P<normal>{_AMOUNT}) Eur "
    r"Tuition fee for KTU, ECIU ?, Nordtek or SGroup doctoral students: "
    r"Early bird until (?P=until) [–-] (?P=early) Eur "
    rf"Standard fee from (?P=start) [–-] (?P<partner>{_AMOUNT}) Eur"
)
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


def registered_prices(c: Candidate, *, fee_only: bool) -> tuple[str, str] | None:
    """Keep the full price visible even when a grant or early rate is possible."""
    if (not c.fee or not c.fee.startswith(("Registration fee", "Early bird until"))
            or c.fee != c.fee_evidence or c.evidence_excerpts.get("fee", c.fee) != c.fee
            or c.source_layer != "1" or not c.source_url or c.registry_id != c.source_url
            or c.source_conflicts or c.sessions or not c.deadline or not c.start_date or not c.end_date
            or not c.deadline < c.start_date <= c.end_date
            or any(c.evidence_sources.get(k) != c.source_url for k in
                   ("fee", "fee_eur", "fee_evidence", "start_date", "end_date", "deadline"))):
        return None
    if price := _REGISTRATION.fullmatch(c.fee):
        if (int(price[1]) != c.fee_eur or c.funding_available is not True
                or c.funding_type != ["registration grant"] or c.funding_scope != c.funding_evidence
                or not _GRANT.fullmatch(c.funding_evidence)
                or c.evidence_excerpts.get("funding", c.funding_evidence) != c.funding_evidence
                or c.evidence_sources.get("funding", c.source_url) != c.source_url
                or any(c.evidence_sources.get(k) != c.source_url for k in
                       ("funding_type", "funding_scope", "funding_available", "funding_evidence"))):
            return None
        en = f"Registration €{price[1]} including lodging and meals · Travel at your expense"
        zh = f"注册费 €{price[1]}，含食宿，差旅自理"
        if fee_only:
            return en, zh
        return (en + " · Competitive grants cover all or part of registration",
                zh + " · 可竞争申请全额或部分注册费补助")
    rates = _TWO_WINDOWS.fullmatch(c.fee)
    if (not rates or c.funding_available is not False or c.funding_scope or c.funding_type
            or not int(rates["early"]) < int(rates["partner"]) < int(rates["normal"]) == c.fee_eur):
        return None
    until = _safe_parse_date(f"{rates['until']} {c.start_date.year}")
    start = _safe_parse_date(f"{rates['start']} {c.start_date.year}")
    if not until or not start or start - until != timedelta(days=1) or start > c.deadline:
        return None
    return (f"€{rates['early']} through {rates['until']} · From {rates['start']}, €{rates['normal']} standard "
            f"or €{rates['partner']} for KTU, ECIU, Nordtek or SGroup doctoral students",
            f"{until.month} 月 {until.day} 日及以前 €{rates['early']} · {start.month} 月 {start.day} 日起常规 €{rates['normal']}，"
            f"KTU 及 ECIU、Nordtek、SGroup 成员院校博士生 €{rates['partner']}")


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
