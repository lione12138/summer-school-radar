"""Evidence-backed application checklist fees, in the currency used by the school."""
from __future__ import annotations

import re
from datetime import date

from .fee_extraction import _fee_currency, _parse_amount, country_tier_fee, registration_tier_fee
from .financial_normalization import FinancialTerms, paid_room_and_board, student_exemption, student_prices
from .localization import _tiered_fee_zh
from .models import Candidate
from .date_extraction import _MONTH_NAME, _safe_parse_date
from .edition_links import _usable
from .run_date import current_date


def registration_window(candidate: Candidate, evidence: dict) -> tuple[str, str] | None:
    """Use an on-site rate only when the exact fee and deadline cite the same portal."""
    fee, deadline = evidence.get("fee", {}), evidence.get("deadline", {})
    url = candidate.application_link
    if (candidate.source_layer != "1" or candidate.deadline_status != "open"
            or not candidate.registry_id or candidate.source_conflicts
            or candidate.sessions or candidate.mode != "in-person" or not candidate.start_date
            or not candidate.deadline or candidate.deadline >= candidate.start_date or not _usable(url)
            or fee.get("url") != url or deadline.get("url") != url
            or fee.get("text") != candidate.fee_evidence or deadline.get("text") != candidate.deadline_evidence
            or any(candidate.evidence_sources.get(k) != url for k in ("fee_evidence", "deadline_evidence"))):
        return None
    amount = re.fullmatch(r"Late registration €([1-9]\d{0,4})", candidate.fee_evidence)
    if not amount or candidate.fee != f"EUR {amount[1]}" or candidate.fee_eur != int(amount[1]):
        return None
    day = rf"({_MONTH_NAME} \d{{1,2}}, 20\d\d)"
    period = re.fullmatch(rf"{re.escape(amount[0])} {day} [–-] {day}", candidate.deadline_evidence)
    if not period or _safe_parse_date(period[2]) != candidate.deadline:
        return None
    start = _safe_parse_date(period[1])
    if not start or not start <= current_date(date.today) <= candidate.deadline:
        return None
    return (f"Late in-person registration costs €{amount[1]} through {period[2]}.",
            f"本阶段线下注册费为 {amount[1]} 欧元，截止日为 {candidate.deadline.year} 年 "
            f"{candidate.deadline.month} 月 {candidate.deadline.day} 日。")


def _free(fee: str, quote: str) -> tuple[str, str] | None:
    if (re.fullmatch(r"no registration fees?|free registration(?:; competitive grants for selected participants)?",
                     fee, re.I)
            and re.fullmatch(r"(?:in all cases,? )?(?:there (?:is|are) )?(?:no registration fees?|"
                             r"free registration|registration is free)(?: but (?:compulsory|mandatory)|"
                             r" for (?:the|this) (?:summer|winter|spring|autumn|training) school"
                             r"| and limited funds are available for travel and local expenses)?"
                             r"[.!]?", quote, re.I)):
        return "Free registration", "免注册费"
    if (re.fullmatch(r"no participation fee", fee, re.I)
            and re.fullmatch(r"(?:there is )?no participation fee(?: for the summer school)?"
                             r"(?:; applicants cover their own accommodation and travel[^.]*)?\.?", quote, re.I)):
        return "No participation fee", "免参与费"
    if fee.casefold() == "free of charge" and re.fullmatch(
        r"(?:the (?:summer school|course) is |program fee 参加費 |participation in the conference is )?"
        r"free of charge(?: 無料)?\s*\.?", quote, re.I,
    ):
        return "No participation fee", "免参与费"
    if fee == quote:
        if re.fullmatch(r"Tuition is covered by the project for all participants, and there is no application fee\.",
                        quote, re.I):
            return "Tuition covered for all participants · No application fee", "所有参与者免学费和申请费"
        if re.fullmatch(r"There is no cost to apply or to attend the (?:tutorial|course|school)\.", quote, re.I):
            return "No application or participation fee", "免申请费和参与费"
    return None


def _tiers(candidate: Candidate, terms: FinancialTerms, quote: str) -> tuple[str, str]:
    """Keep the neutral prompt if evidence does not verify every price and its audience."""
    options = terms.fee_options
    fee = terms.participation_fee
    if match := re.fullmatch(
        r"students/postdocs EUR (\d{1,6}),? academic EUR (\d{1,6}),? industry EUR (\d{1,6})", quote, re.I,
    ):
        if (tuple(t.conditions.strip("()") for t in options) == ("students/postdocs", "academic", "industry")
                and all(t.currency == "EUR" and t.amount == int(n) > 0 for t, n in zip(options, match.groups()))
                and terms.fee_eur in {t.amount for t in options}):
            return (f"Students and postdocs €{match[1]} · Academic €{match[2]} · Industry €{match[3]}",
                    f"学生及博士后 €{match[1]} · 其他学术人员 €{match[2]} · 企业人员 €{match[3]}")
    # The named exemption is for participation. It does not include free housing.
    if len(options) == 3 and options[2].amount == 0 and (table := re.fullmatch(
        r"Participant Participation fee (Students of (?:the )?([\w'’ -]{3,85})) Free "
        r"(External participants [—–-] without accommodation) (€[\d,]+) "
        r"(External participants [—–-] with accommodation)\* (€[\d,]+) "
        r"\*The accommodation package additionally includes housing, from [A-Za-z]+ \d{1,2} to [A-Za-z]+ \d{1,2}, "
        r"20\d\d ?\. Fee eligibility is subject to proof of status, such as a certificate of enrolment or valid student card\.",
        quote,
    )):
        standard, bundled, _ = options
        if (fee == f"{table[3]} {table[4]} / {table[5]} {table[6]} / {table[1]} Free"
                and 0 < standard.amount == terms.fee_eur < bundled.amount
                and re.search(r"\b(?:universit\w*|institute|college|school)\b", table[2], re.I)
                and not re.search(r"\b(?:or|except|only|if|unless)\b", table[2], re.I)):
            return (f"External participants {table[4]} without housing or {table[6]} with housing · "
                    f"{table[1]} pay no participation fee with proof of status",
                    f"校外人员不含住宿 {table[4]}，含住宿 {table[6]} · {table[2]} 学生凭在读证明免参与费")
    if len(options) == 2:
        sessions = ("per participant for one session", "per participant for both sessions")
        if (tuple(t.conditions for t in options) == sessions
                and (quote == fee or paid_room_and_board(candidate) == "included_except_weekends")):
            return fee, _tiered_fee_zh(fee)
        source = {"fee": fee, "fee_evidence": quote}
        if country_tier_fee(quote) == source:
            zh = _tiered_fee_zh(fee)
            if zh.startswith("按官网分组"):
                return fee, zh
        if candidate.start_date and registration_tier_fee(quote, candidate.start_date) == source:
            labels = {"early registration": "早鸟注册", "late registration": "晚期注册", "regular registration": "常规注册"}
            if all(t.conditions in labels for t in options):
                return fee, " · ".join(f"{labels[t.conditions]} €{t.amount:g}" for t in options)
    return "Multiple rates, check which applies", "有多档收费，需核对适用档位"


_NUMBER = r"(?:[1-9]\d{0,2}(?:,\d{3}){1,2}|[1-9]\d{0,7})(?:\.\d{1,2})?"
_PRICE = rf"(?:(?:€\s*|USD \$?|CHF |EUR ){_NUMBER}|{_NUMBER}\s*(?:€|Euro|EUR|JPY|Kč))"
_SINGLE = re.compile(
    rf"(?:(?:participants will be required to pay a |the )?(?P<label>tuition|registration|participation|total) "
    rf"fees?(?: for the (?:programme|full week))?(?:\s*:| is| of)? )?(?P<price>{_PRICE})"
    r"(?P<refund> and is non-refundable)?(?:\.-)?\.?", re.I,
)
_LABELS = {
    "tuition": ("Tuition", "学费"), "registration": ("Registration", "注册费"),
    "participation": ("Participation", "参与费"), "total": ("Programme fee", "项目费"),
}


def _money(token: str) -> tuple[str | None, float | None]:
    value = _parse_amount(re.sub(r"[^\d,.]", "", token))
    return _fee_currency(token.replace("Euro", "EUR")) or ("CZK" if token.endswith("Kč") else None), value


def _single(candidate: Candidate, terms: FinancialTerms, fee: str, quote: str) -> tuple[str, str] | None:
    # A normalized single price may be just one row of the actual fee table.
    # Accept only a complete tariff or a fully understood continuation.
    if match := re.fullmatch(r"Academia €([1-9]\d{0,5}) PhD Student €([1-9]\d{0,5}) Industry €([1-9]\d{0,5})", quote, re.I):
        if fee == f"€{match[1]}" and terms.fee_eur == int(match[1]):
            return (f"Academia €{match[1]} · PhD students €{match[2]} · Industry €{match[3]}",
                    f"学术人员 €{match[1]} · 博士生 €{match[2]} · 企业人员 €{match[3]}")
        return None
    text = quote.replace("Tuition f ees", "Tuition fees")
    if match := re.fullmatch(r"Tuition fees: ([1-9]\d{0,5})€ Other costs: ([1-9]\d{0,5})€ for didactic materials", text, re.I):
        total = sum(map(int, match.groups()))
        if fee == f"€{total}" and terms.fee_eur == total:
            return f"Tuition €{match[1]} + materials €{match[2]}", f"学费 €{match[1]} + 材料费 €{match[2]}"
        return None
    if match := re.fullmatch(
        r"Tuition fees: ([1-9]\d{0,5})€ for on campus attendance ([1-9]\d{0,5})€ for online attendance", text, re.I,
    ):
        if fee == f"{match[1]}€ for on campus attendance" and terms.fee_eur == int(match[1]):
            return f"On campus €{match[1]} · Online €{match[2]}", f"线下 €{match[1]} · 线上 €{match[2]}"
        return None
    if fee == quote:
        text = text.removesuffix(" Pay fees by Debit/Credit Card or PayPal online using the dedicated Payment Form")
        text = text.removesuffix(" The fee covers accommodation and meals during the week, the lectures, the seminars"
                                 " and the cultural activities. Travel costs are the participants' responsibility.")
        price, _, heading = text.partition(" (Includes morning coffee breaks, a social dinner and a guided tour) ")
        if heading and candidate.title.startswith(heading):
            text = price
    elif fee.replace(" includes ", " including ") == quote.rstrip("."):
        text = text.removesuffix(" including accommodation, meals, local transport and field visits.")
    elif not re.fullmatch(_PRICE, fee, re.I):
        return None
    if not (match := _SINGLE.fullmatch(text)):
        return None
    price = match["price"]
    currency, value = _money(price)
    if (not currency or not value or currency == "EUR" and value != terms.fee_eur
            or re.fullmatch(_PRICE, fee, re.I) and _money(fee) != (currency, value)):
        return None
    en, zh = _LABELS.get((match["label"] or "").casefold(), ("", ""))
    return (f"{en} {price}".strip() + (" · Non-refundable" if match["refund"] else ""),
            f"{zh} {price}".strip() + (" · 不可退款" if match["refund"] else ""))


def fee_note(candidate: Candidate, terms: FinancialTerms, quote: str) -> tuple[str, str] | None:
    """Keep local currency and price tiers. A zero registration fee says nothing about board."""
    if terms.fee_status != "stated" or not quote.strip() or not terms.participation_fee.strip():
        return None
    fee = " ".join(terms.participation_fee.split())
    quote = " ".join(quote.split())
    if candidate.fee_evidence and quote != " ".join(candidate.fee_evidence.split()):
        return None
    if terms.fee_eur == 0:
        if terms.fee_options:
            return None
        if candidate.fee_eur == 0 and (rates := student_prices(candidate)):
            return rates
        return _free(fee, quote)
    if exemption := student_exemption(candidate):
        kind, group = exemption
        name = "注册费" if kind == "registration" else "参与费"
        return f"Free {kind} for {group} students · Other rates not stated", f"{group} 学生免{name} · 其他费率未说明"
    if rates := student_prices(candidate, fee_only=True):
        return rates
    if len(terms.fee_options) > 1:
        return _tiers(candidate, terms, quote)
    package = paid_room_and_board(candidate)
    if package == "lodging_charge":
        return f"Lodging and meals {fee}", f"食宿费 {fee}"
    if (package == "included" and (rate := re.fullmatch(r"€(\d{1,6}) per participant", fee))
            and int(rate[1]) == terms.fee_eur):
        return fee, _tiered_fee_zh(fee)
    return _single(candidate, terms, fee, quote)
