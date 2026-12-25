"""Extract one clearly attributed participant price or support statement from a verified child page."""
from __future__ import annotations

import re

from .extract import FUNDING_PATTERNS, PARTICIPANT_PAYMENT_RESPONSIBILITY_PATTERN, _funding_is_offered
from .fee_extraction import _COUNTRY_PRICE, _fee_to_eur, country_tier_fee, fee_conflicts_with_evidence
from .financial_evidence import AWARD_RESTRICTION
from .financial_normalization import _CONDITIONAL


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
