"""Extract one clearly attributed participant price or support statement from a verified child page."""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

from .extract import FUNDING_PATTERNS, PARTICIPANT_PAYMENT_RESPONSIBILITY_PATTERN, _funding_is_offered
from .fee_extraction import _COUNTRY_PRICE, _fee_currency, _fee_to_eur, country_tier_fee, fee_conflicts_with_evidence
from .financial_evidence import AWARD_RESTRICTION
from .financial_normalization import _CONDITIONAL
from .models import Page
from .utils import clean_space


_LABEL = r"(?:registration|participation|course|tuition|program(?:me)?) fees?"
_PRICE_LABEL = rf"(?:\b(?:{_LABEL}|tuition)\b|^(?:what (?:is|are) )?(?:the )?fees?\b)"
_CHARGE = re.compile(
    rf"{_PRICE_LABEL}\s*(?:is|are|of|:|[-–—]|\?\s*(?:it is|a:)?)?\s*"
    rf"(?P<price>{_COUNTRY_PRICE})(?![\w/–—-])", re.I,
)
_FREE = re.compile(
    rf"\b(?:no {_LABEL}(?: (?:is|are|will be) charged)?|(?:registration|participation|tuition|{_LABEL})"
    r"(?: is| are|:) free(?: of charge)?)(?= (?:but compulsory|and mandatory)\b|[.!]|$)", re.I,
)
_SPECIAL = re.compile(
    r"\b(?:deposit|instal+ments?|discount\w*|reduced|waived|early[- ]bird|members?|membership|"
    r"provisional|tentative|estimated|starting|grants?|scholarships?|waivers?|"
    r"subject to|only|if|unless|instead of|up to|accounts?|website|online only)\b", re.I,
)
_MONEY = re.compile(_COUNTRY_PRICE, re.I)
_OTHER_COST = re.compile(
    r"^(?:(?:a|an|the|optional|refundable|travel) )?"
    r"(?:scholarships?|grants?|bursar(?:y|ies)|accommodation|lodging|travel|deposits?)\b", re.I,
)
_QUESTION = r"(?:what|how much) (?:is|are)"
_PREFIX = re.compile(
    rf"(?:(?:{_LABEL}|fees?|costs?|tuition|registration)(?: and funding)?\s+)?"
    rf"(?:{_QUESTION} (?:the )?(?:{_LABEL}|fees?)\? )?"
    rf"(?:(?:{_QUESTION}|there (?:is|are)|participants pay) )?(?:(?:the|a|an) )?", re.I,
)


_UNCLEAR_TABLE = re.compile(
    r"\b(?:provisional|tentative|preliminary|estimated?|indicative|draft|subject to change|early[- ]bird|"
    r"mandatory|compulsory|surcharges?|deposits?|extra|additional|must pay|to be confirmed|"
    r"(?:processing|administrative|application|service) (?:fees?|charges?)|"
    r"per (?:day|night|week|month|session)|plus tax|excluding tax|waivers?|discounts?)\b", re.I,
)


def external_fee_table(page: Page, profile: dict) -> dict:
    """Only a named student exemption and two explicit external housing options."""
    if page.stale_if_error or _UNCLEAR_TABLE.search(page.text) or len(_MONEY.findall(page.text)) != 2:
        return {}
    soup = BeautifulSoup(page.html, "html.parser")
    for hidden in soup.select('script, style, template, noscript, [hidden], [aria-hidden="true" i], del, s, strike'):
        hidden.decompose()
    for hidden in soup.find_all(style=re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)):
        hidden.decompose()
    tables = soup.find_all("table")
    if len(tables) != 1 or tables[0].select_one("[rowspan], [colspan]"):
        return {}
    table = tables[0]
    rows = [[clean_space(cell.get_text(" ")) for cell in tr.find_all(["th", "td"], recursive=False)]
            for tr in table.find_all("tr")]
    if (len(rows) != 4 or any(len(row) != 2 for row in rows)
            or rows[0][0].lower() != "participant" or not re.fullmatch(_LABEL, rows[0][1], re.I)):
        return {}
    quote = clean_space(table.get_text(" "))
    if quote != " ".join(cell for row in rows for cell in row) or page.text.count(quote) != 1:
        return {}
    tiers = {}
    for label, price in rows[1:]:
        if (re.fullmatch(r"Students of (?:the )?[A-ZÀ-ÖØ-Þ][^\d:;*]{2,85}", label)
                and re.search(r"\b(?:universit\w*|institute|college|school)\b", label, re.I)
                and not re.search(r"\b(?:or|except|only|if|unless)\b", label, re.I)
                and price.lower() == "free"):
            tiers["student"] = (label, price)
            continue
        option = re.fullmatch(
            r"External participants\s*[-–—:]\s*(with|without) (?:accommodation|housing)\*?", label, re.I,
        )
        if not option or not _MONEY.fullmatch(price):
            return {}
        tiers[option[1].lower()] = (label.rstrip("*"), price)
    if len(tiers) != 3:
        return {}
    base, package = tiers["without"][1], tiers["with"][1]
    amount, bundled = _fee_to_eur(base, profile), _fee_to_eur(package, profile)
    if not amount or not bundled or amount >= bundled or _fee_currency(base) != _fee_currency(package):
        return {}
    suffix = page.text.partition(quote)[2]
    proof = re.match(r".{0,160}?Fee eligibility is subject to proof of status[^.!?]{0,140}[.!]", suffix, re.I)
    if proof:
        quote += proof[0]
    if quote not in clean_space(soup.get_text(" ")):
        return {}
    fee = " / ".join(" ".join(tiers[k]) for k in ("without", "with", "student"))
    return {"fee": fee, "fee_eur": amount, "fee_evidence": quote}


def _fees(text: str, profile: dict) -> dict:
    # Split on sentence boundaries, never on a decimal point or a question/answer boundary.
    if re.search(r"\b(?:per (?:day|night|week|month|session)|additional (?:mandatory )?fees?|"
                 r"applies (?:only )?to|only for|conditions apply|restrictions apply|restricted to|reserved for|"
                 r"subject to change|other participants pay|"
                 r"(?:this|the) (?:price|rate|fee) (?:is )?(?:only|exclusively|provisional|tentative))\b", text, re.I):
        return {}
    result = {}
    for sentence in re.split(r"(?<=[.!])\s+", text):
        prices = list(_MONEY.finditer(sentence))
        free = _FREE.search(sentence)
        if not prices and not free:
            continue
        if not re.search(_PRICE_LABEL, sentence, re.I) and not free:
            if not _OTHER_COST.search(sentence):
                return {}
            continue
        if result or len(sentence) > 300 or _SPECIAL.search(sentence):
            return {}
        if free:
            if prices or "?" in sentence[free.end():] or not _PREFIX.fullmatch(sentence[:free.start()]):
                return {}
            fee = free[0]
            amount = 0.0
        else:
            tiers = country_tier_fee(sentence) if len(prices) == 2 else {}
            charge = _CHARGE.search(sentence)
            if tiers and _PREFIX.fullmatch(sentence.split(tiers["fee_evidence"], 1)[0]):
                fee = tiers["fee"]
            elif charge and _PREFIX.fullmatch(sentence[:charge.start()]) and len(prices) == 1 and re.fullmatch(
                r"(?:[, ]+(?:includes?|including|excluding)\b[^?]*| for all participants)?[.!]?",
                sentence[charge.end():], re.I,
            ):
                fee = charge["price"]
            else:
                return {}
            amount = _fee_to_eur(fee, profile)
            if amount is None or fee_conflicts_with_evidence(fee, sentence):
                return {}
        result = {"fee": fee, "fee_eur": amount, "fee_evidence": sentence}
    return result


_NO_AID = re.compile(
    r"\b(?:no (?:funding|financial (?:support|aid|assistance)) (?:is |will be )?(?:available|offered|provided)"
    r"|(?:funding|financial (?:support|aid|assistance)) (?:is|will be) not (?:available|offered|provided)"
    r"|participants must (?:pay|cover) all (?:their )?(?:own )?(?:costs|expenses))\b", re.I,
)
_AWARD = r"(?:grants?|scholarships?|waivers?|bursar(?:y|ies)|fellowships?|stipends?|support|funding|assistance)"
_OFFER = re.compile(
    rf"\b(?:(?:{_AWARD}|accommodation|meals|travel(?: costs?)?)(?: of (?:up to )?{_COUNTRY_PRICE})? "
    r"(?:(?:is|are|will be) (?:available|provided|offered|awarded|covered|reimbursed)|covers? up to)"
    r"|(?:may apply for|(?:will )?receive|(?:we|the school) (?:offer|provide)s?) "
    rf"(?:(?:a|an|full|travel|tuition|fee|financial|competitive|limited) )*{_AWARD}"
    r"|(?:are|will be) fully funded)\b", re.I,
)
_EVERYONE = r"(?:all|every|each) (?:(?:accepted|admitted) )?(?:participants?|students?)"
_UNIVERSAL = re.compile(
    rf"\b(?:{_EVERYONE} (?:will receive|receive|are fully funded)|(?:for|to) {_EVERYONE})\b", re.I,
)
_LIMITED = re.compile(
    rf"\b(?:(?:\d+|one|two|three|four|five|several|a few) (?:travel )?{_AWARD}|selected|if|only)\b", re.I,
)
_UNCERTAIN = re.compile(
    r"\b(?:may be|might|could|possibly|pending|employer|home (?:institution|university)|last year|conditions apply|"
    r"previously|no|unless|without|cannot|not (?!guaranteed)|by (?:the )?(?:participants|students))\b", re.I,
)


def _funding(text: str) -> dict:
    # Retain the complete, contiguous answer, including any nearby limitations.
    # A question is never proof of the benefit it asks about.
    question, _, answer = text.rpartition("?")
    if question and (re.search(r"[.!?]", question) or not re.search(
        rf"\b(?:{_AWARD}|financial aid|costs|travel|accommodation)\b", question, re.I,
    )):
        return {}
    answer = answer.strip()
    if not answer or len(answer) > 350:
        return {}
    remaining, denials = _NO_AID.subn("", answer)
    if denials:
        if _OFFER.search(remaining) or re.search(r"\b(?:except|unless|only|for|to|if)\b", remaining, re.I):
            return {}
        return {"funding_available": False, "funding_type": [], "funding_evidence": answer}
    if _UNCERTAIN.search(answer):
        return {}
    offers = [s for s in re.split(r"(?<=[.!])\s+", answer) if _OFFER.search(s)]
    if not offers and re.search(PARTICIPANT_PAYMENT_RESPONSIBILITY_PATTERN, answer, re.I):
        return {"funding_available": False, "funding_type": [], "funding_evidence": answer}
    if len(offers) != 1:
        return {}
    offer = offers[0]
    kinds = [kind for kind, pattern in FUNDING_PATTERNS.items() if _funding_is_offered(offer, pattern)]
    if not kinds:
        return {}
    scope = answer
    if not (_CONDITIONAL.search(answer) or AWARD_RESTRICTION.search(answer)):
        if _LIMITED.search(answer):
            # The normalizer needs a conditional marker even for a spelled-out award count.
            scope = f"Not guaranteed. {answer}"
        elif not _UNIVERSAL.search(offer):
            return {}
    return {"funding_available": True, "funding_type": kinds, "funding_evidence": answer, "funding_scope": scope}


def cost_fields(text: str, role: str, profile: dict) -> dict:
    """Identity and edition checks belong to the caller. Never infer one role from the other."""
    if role == "fees":
        return _fees(text.strip(), profile)
    if role == "funding":
        return _funding(text.strip())
    return {}
