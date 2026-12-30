from __future__ import annotations

from datetime import date
import re

from .date_extraction import _NAMED_DATE, _all_deadlines, _safe_parse_date
from .utils import clean_space, first_match


SUPPORTED_FEE_CURRENCIES = {
    "EUR",
    "USD",
    "GBP",
    "CHF",
    "CNY",
    "RMB",
    "JPY",
    "INR",
    "KRW",
    "SGD",
    "AUD",
    "CAD",
}


_PRICE = r"(?:EUR|GBP|CHF|CNY|RMB|JPY|INR|KRW|(?:USD|SGD|AUD|CAD)(?:\s?\$)?|€|\$|£)\s?\d+(?:[.,]\d+)*"
_REQUIRED_FEE = re.compile(
    r"(?:^|(?<=[.,!?;]\s))participants (?:must|(?:are|will be) required to) pay (?:a |the )?"
    rf"(?:registration|participation|course|tuition) fee of ({_PRICE})(?=\s*(?:\.(?:\s|$)|$))", re.I,
)
_COUNTRY_PRICE = rf"(?:{_PRICE}|\d+(?:[.,]\d+)*\s?(?:EUR|USD|GBP|€|\$|£))"
_STUDENT_TARIFF = (
    r"\b(?:the )?(?:course|school|programme|participation) is free(?: of charge)? for "
    r"(?P<students>(?:[\w, ’'-]{1,75} )?students)[.;] "
    r"(?P<payers>postdocs?(?: and non-academic)?|(?:all )?other participants|non-students) "
    r"(?:participation costs|(?:must )?pay)\b"
)
STUDENT_WAIVER = re.compile(
    _STUDENT_TARIFF + rf" (?P<price>{_COUNTRY_PRICE})(?:\.(?=\s|$)|$)", re.I,
)
_FREE_REGISTRATION = r"\b(?:no registration fees?|registration is free(?: of charge)?|free registration)\."
_SERVICE = r"(?:lunch|meal|materials)"
_SERVICE_CHARGE = rf"(?P<price>{_COUNTRY_PRICE}) (?P<service>{_SERVICE}) fee"
_MUST_PAY = r"(?:needs to be paid|must be paid|is mandatory|is compulsory)"
MANDATORY_SERVICE = re.compile(
    _FREE_REGISTRATION + rf"(?P<context>.{{0,240}}?)\b(?:a |the ){_SERVICE_CHARGE} {_MUST_PAY}"
    r"(?: (?:at|upon|during) (?:the )?registration(?: phase)?)?(?:\.(?=\s|$)|$)", re.I,
)
_CONFIRMATION_PAYMENT = re.compile(
    rf"\b(?:participation|registration|place) (?:is|will be) confirmed upon payment of the {_SERVICE_CHARGE}\.", re.I,
)
_COUNTRY_GROUP = (
    r"for (?:(?:participants|students|applicants) (?:(?:who are )?(?:currently )?(?:living|residing) in|from)"
    r"|residents of) (?:[a-z-]+ ){1,5}countries\*?"
)
_COUNTRY_TIERS = re.compile(
    r"\b(?P<label>(?:(?:provisional|tentative) )?(?:participation|registration|course|tuition) fee"
    r"(?: \((?:without|excluding) (?:accommodation|lodging|housing)\))?(?: is|:)?) "
    rf"(?P<first>{_COUNTRY_PRICE}) (?P<group1>{_COUNTRY_GROUP})(?: and | or |; )"
    rf"(?P<second>{_COUNTRY_PRICE}) (?P<group2>{_COUNTRY_GROUP})(?:\.(?=\s|$)|$)", re.I,
)
_ACADEMIC_PRICES = re.compile(
    rf"\b(?:(?P<student>students?\s*/\s*post-?docs?)\s*:?\s*(?P<student_price>{_PRICE})\s+)?"
    rf"(?P<academic>academia|academic)\s*:?\s*(?P<academic_price>{_PRICE})\s+"
    rf"(?:(?P<doctoral>PhD students?)\s*:?\s*(?P<doctoral_price>{_PRICE})\s+)?"
    rf"industry\*?\s*:?\s*(?P<industry_price>{_PRICE})", re.I,
)
_EDUCATIONAL_PRICES = re.compile(
    rf"\bfull (?:academic )?price\s*:\s*(?P<full>{_PRICE})\s+"
    rf"educational (?:discounted )?price\s*:\s*(?P<education>{_PRICE})", re.I,
)
_EXTERNAL_OPTIONS = re.compile(
    rf"(External participants\s*[-–—:]\s*without (?:accommodation|housing)) ({_COUNTRY_PRICE}) / "
    rf"(External participants\s*[-–—:]\s*with (?:accommodation|housing)) ({_COUNTRY_PRICE}) / "
    r"(Students of [^/\d]{3,90}) Free", re.I,
)
_OTHER_PAYMENT = re.compile(
    r"\b(?:salar(?:y|ies)|stipends?|studentships?|wages?|reimbursements?|cancell?ations?|refunds?|"
    r"receive (?:approximately )?[£€$][\d,.]+ per (?:week|month|day)|"
    r"receive (?:a |an )?(?:maximum )?award of [£€$][\d,.]+|"
    r"receive [\$£€][\d,.]+ in (?:their|your|a) research account|"
    r"travel costs? to/from [^.;]{1,120} will be provided|"
    r"administrati(?:on|ve) (?:fees?|charges?)|processing fee|penalt(?:y|ies)|"
    r"(?:registration|travel) grants?|scholarships?|bursar(?:y|ies)|funds (?:will )?cover)\b", re.I,
)
_PARTICIPATION_CHARGE = re.compile(
    rf"(?:\b(?:course|registration|participation|tuition|programme) |^|[.;!]\s*)"
    rf"fees?\s*(?:is|of|:|-)?\s*(?P<price>{_COUNTRY_PRICE})", re.I,
)
# Flattened factsheets can run a daily living estimate into a programme
# heading and its year. Neither that rate nor a concession for a selected
# group establishes the ordinary course price.
_NONSTANDARD_PRICE = re.compile(
    rf"(?<!\w)(?:application fee\s*:?\s*(?:of\s+|is\s+|there is an?\s+)?{_COUNTRY_PRICE}"
    rf"|(?:{_COUNTRY_PRICE})\s+fee to submit an? (?:online )?application\b"
    r"|(?:estimated )?(?:accommodation|housing|lodging|living)(?: and living)? costs?\s*:\s*"
    rf"(?:about |approximately )?{_COUNTRY_PRICE}\s*(?:per\s+|/)(?:day|night|week|month)\b"
    rf"|selected (?:participants|students|applicants) pay a reduced (?:registration |participation )?fee of "
    rf"{_COUNTRY_PRICE}(?!\w))", re.I,
)
_STUDENT_LABEL = (
    r"\b(?:registration|participation) fees?\b\s*[:–—-]?\s*"
    r"(?P<group>(?:(?:master['’]?s|doctoral|undergraduate|phd) )?students)\b\s*[:–—-]?\s*"
)
_STUDENT_TIERS = re.compile(
    _STUDENT_LABEL + rf"(?P<student>{_COUNTRY_PRICE})\s*[,;/]?\s+all other participants\b\s*[:–—-]?\s*"
    rf"(?P<ordinary>{_COUNTRY_PRICE})", re.I,
)

_REGISTRATION_ROW = re.compile(
    r"\b(early(?:[- ]bird)?|late|regular) registration:\s*([^()]{1,65}?)\s*"
    rf"\(deadline:\s*({_NAMED_DATE})\)", re.I,
)
_MEMBERSHIP_RATES = re.compile(
    rf"\b(?:(?:registration|participation|course|tuition) )?fees?: ({_COUNTRY_PRICE}) "
    r"for ((?:(?-i:[A-Z][A-Za-z-]{1,25}) )?members) (?:and|or) "
    rf"({_COUNTRY_PRICE}) for (non[- ]?members), payable by ({_NAMED_DATE})(?:\.(?=\s|$)|$)", re.I,
)


def membership_fee(text: str, start: date) -> dict:
    """Preserve both eligibility groups without treating a payment date as a price."""
    if not re.search(r"\bnon[- ]?members, payable by\b", text, re.I):
        return {}
    rows = list(_MEMBERSHIP_RATES.finditer(text))
    conflict = {"fee": "", "source_conflicts": ["Cannot verify membership prices and payment date."]}
    if len(rows) != 1:
        return conflict
    row = rows[0]
    # A preceding milestone can run into the fee label on a flattened page.
    # Exclude optional services, deposits, additional charges and mixed rates.
    prior = text[:row.start()].rstrip()
    outside = text[:row.start()] + " " + text[row.end():]
    if ((prior and not re.search(r"(?:[.!?;]|\b20\d\d)$", prior))
            or _free_participation_fee(text) or re.search(rf"{_COUNTRY_PRICE}(?!\w)", outside, re.I)
            or len(re.findall(r"\b(?:payable by|payment deadline)\b", text, re.I)) != 1):
        return conflict
    due = _safe_parse_date(row[5])
    currency = _fee_currency(row[1])
    if (not due or not 0 <= (start - due).days < 365
            or any(token.startswith("$") or token.endswith("$") for token in (row[1], row[3]))
            or any(day > due for day, _ in _all_deadlines(text, start))
            or not currency or currency != _fee_currency(row[3])):
        return conflict
    amounts = [re.sub(r"[^\d.,]", "", token) for token in (row[1], row[3])]
    member, regular = map(_parse_amount, amounts)
    if member is None or regular is None or not 0 < member <= regular:
        return conflict
    # The non-member price governs the public tier, never the member discount.
    fee = f"{currency} {amounts[0]} for {row[2]} / {currency} {amounts[1]} for {row[4]}"
    return {"fee": fee, "fee_evidence": row[0]}


def registration_tier_fee(text: str, start: date) -> dict:
    """Keep the two cutoffs in the quote, never as amounts or the application deadline."""
    rows = list(_REGISTRATION_ROW.finditer(text))
    if len(rows) < 2 or not rows[0][1].lower().startswith("early"):
        return {}
    early, late = rows[:2]
    blocked = {"fee": "", "fee_eur": None, "source_conflicts": ["Cannot verify early and late registration rates."]}
    if (len(rows) != 2 or late[1].lower() not in {"late", "regular"}
            or text[early.end():late.start()].strip(" ;") or _free_participation_fee(text)):
        return blocked
    # Restrict the price context to adjacent terms. An edition year followed
    # by an association acronym in a heading need not be a currency amount.
    before = text[max(0, early.start() - 100):early.start()].rsplit(". ", 1)[-1]
    after = re.split(r"\. |\b(?:cancellation policy|refunds?)\b", text[late.end():late.end() + 100], flags=re.I)[0]
    context = before + " " + after
    outside = re.sub(r"\beuros?\b", "EUR", text[:early.start()] + " " + text[late.end():], flags=re.I)
    if (_PARTICIPATION_CHARGE.search(outside)
            or re.search(_COUNTRY_PRICE, re.sub(r"\beuros?\b", "EUR", context, flags=re.I), re.I)
            or re.search(r"\b(?:members?|students?|eligible|residents?|discounted|reduced|only|if|subject to|"
                         r"limited to|subsidised|subsidized|optional|virtual|remote|online)\b", context, re.I)):
        return blocked
    cutoffs = [_safe_parse_date(row[3]) for row in rows]
    if not (all(cutoffs) and cutoffs[0] < cutoffs[1] <= start and (start - cutoffs[0]).days < 365):
        return blocked
    for row, cutoff in zip(rows, cutoffs):
        stated = re.findall(rf"\b{re.escape(row[1])} registration deadline:? ({_NAMED_DATE})\b", text, re.I)
        if any(_safe_parse_date(value) != cutoff for value in stated):
            return blocked
    prices = [re.sub(r"\beuros?\b", "EUR", row[2], flags=re.I) for row in rows]
    if not all(re.fullmatch(_COUNTRY_PRICE, price, re.I) and _fee_currency(price) == "EUR" for price in prices):
        return blocked
    amounts = [re.sub(r"[^\d.,]", "", price) for price in prices]
    first, second = map(_parse_amount, amounts)
    if first is None or second is None or not 0 < first <= second:
        return blocked
    fee = " / ".join(f"EUR {amount} {row[1].lower()} registration" for row, amount in zip(rows, amounts))
    return {"fee": fee, "fee_evidence": text[early.start():late.end()]}


def country_tier_fee(text: str) -> dict[str, str]:
    """Keep the two quoted rates together so the ordinary EUR conversion uses the upper rate."""
    tiers = list(_COUNTRY_TIERS.finditer(text))
    if len(tiers) != 1:
        return {}
    match = tiers[0]
    currency = _fee_currency(match["first"])
    if not currency or currency != _fee_currency(match["second"]):
        return {}
    # The fee options parser reads ISO codes. Keep the source's symbols in the evidence.
    amounts = [re.sub(r"[^0-9.,]", "", match[key]) for key in ("first", "second")]
    if any(_parse_amount(amount) is None for amount in amounts):
        return {}
    fee = (f"{match['label']} {currency} {amounts[0]} {match['group1']} / "
           f"{currency} {amounts[1]} {match['group2']}")
    return {"fee": fee, "fee_evidence": match[0]}


def _labelled_prices(text: str) -> tuple[str, list[tuple[str, str]]] | None:
    """Preserve adjacent ticket prices and their audiences in the same record."""
    # The programme duration is one selectable session. Keep the optional
    # bundle in the public price breakdown without pricing it as one session.
    pair = re.fullmatch(
        rf"({_PRICE}) (per participant for one session) ({_PRICE}) (per participant for both sessions)",
        text, re.I,
    )
    if pair and _fee_currency(pair[1]) == _fee_currency(pair[3]):
        single, bundle = (_parse_amount(re.sub(r"^[^\d]+", "", pair[i])) for i in (1, 3))
        if single and bundle and 0 < single <= bundle:
            return text, [(pair[2], pair[1]), (pair[4], pair[3])]
    # Canonical table output. Keep the ordinary external price first even
    # when the optional package costs more and a named group is exempt.
    if match := _EXTERNAL_OPTIONS.fullmatch(text):
        currency = _fee_currency(match[2])
        if currency and currency == _fee_currency(match[4]):
            return text, [(match[1], match[2]), (match[3], match[4]), (match[5], f"{currency} 0")]
    match = _ACADEMIC_PRICES.search(text)
    if match:
        prices = [(match["academic"], match["academic_price"]), ("industry", match["industry_price"])]
        if match["doctoral"]:
            prices.insert(1, (match["doctoral"], match["doctoral_price"]))
        if match["student"]:
            prices.insert(0, (match["student"], match["student_price"]))
        return match[0], prices
    match = _EDUCATIONAL_PRICES.search(text)
    if match:
        return match[0], [("full", match["full"]), ("educational", match["education"])]
    return None


def _non_fee_payment(text: str) -> bool:
    """A salary, award or cancellation charge alone cannot substantiate tuition."""
    return bool(_OTHER_PAYMENT.search(text)) and not _PARTICIPATION_CHARGE.search(text)


def _without_other_payments(text: str) -> str:
    # Keep a separator so a genuine fee on either side cannot absorb the
    # next section's dates. Do not remove the whole unpunctuated paragraph.
    text = _NONSTANDARD_PRICE.sub("; ", text)
    if not _OTHER_PAYMENT.search(text):
        return text
    # Remove whole non-price clauses before the looser table and student
    # matchers can strip the words explaining who pays whom.
    clauses = re.split(r"(?<=[.!?;])\s+|\n+", text)
    return " ".join(clause for clause in clauses if not _non_fee_payment(clause))


def fee_conflicts_with_evidence(fee: str, evidence: str) -> bool:
    """Reject a bare amount taken only from a non-tuition clause by the model."""
    if charge := _itemized_charge(evidence) or _restricted_charge(evidence):
        return (not charge["fee"] or _fee_currency(fee) != _fee_currency(charge["fee"])
                or _fee_to_eur(fee, _IDENTITY_RATES) != _fee_to_eur(charge["fee"], _IDENTITY_RATES))
    if _non_fee_payment(fee) or _non_fee_payment(evidence):
        return True
    if _NONSTANDARD_PRICE.search(evidence):
        # Require prices in the remainder, not merely a matching year.
        retained = re.sub(r"\beuros?\b", "EUR", _without_other_payments(evidence), flags=re.I)
        evidence = " ".join(re.findall(_COUNTRY_PRICE, retained, re.I))
    elif not _OTHER_PAYMENT.search(evidence):
        return False
    retained = _without_other_payments(evidence)
    numbers = re.findall(r"\d+(?:[.,]\d+)*", fee)
    allowed = {_parse_amount(n) for n in re.findall(r"\d+(?:[.,]\d+)*", retained)}
    return any(_parse_amount(n) not in allowed for n in numbers)


_IDENTITY_RATES = {"financial_access": {"approximate_currency_to_eur": dict.fromkeys(SUPPORTED_FEE_CURRENCIES, 1)}}
_ITEMIZED_TOTAL = re.compile(
    rf"\bProgram(?:me)? Fees? \((20\d\d)\) Tuition ({_PRICE}) Transcript Fee\*? ({_PRICE}) "
    rf"Health (?:&|and) Evacuation Insurance ({_PRICE}) Room (?:&|and) Board ({_PRICE}) "
    rf"TOTAL:\s*({_PRICE})(?!\w|[,.]\d)", re.I,
)


def _itemized_charge(text: str, start: date | None = None) -> dict:
    """A single edition, one currency, and a total reconciled with every line item."""
    if not re.search(r"\bProgram(?:me)? Fees? \(20\d\d\) Tuition\b", text, re.I):
        return {}
    blocks = list(_ITEMIZED_TOTAL.finditer(text))
    problem = {"fee": "", "source_conflicts": ["Unverified programme fee total or edition."]}
    if len(blocks) != 1 or len(re.findall(r"\bProgram(?:me)? Fees? \(20\d\d\)", text, re.I)) != 1:
        return problem
    block = blocks[0]
    if start and int(block[1]) != start.year:
        return problem
    prices = block.groups()[1:]
    amounts = [_parse_amount(re.sub(r"^[^\d]+", "", token)) for token in prices]
    if (len({_fee_currency(token) for token in prices}) != 1 or not all(amounts)
            or len(re.findall(r"\bTOTAL:", text, re.I)) > 1
            or round(sum(amounts[:-1]), 2) != amounts[-1]):
        return problem
    return {"fee": prices[-1], "fee_evidence": block[0]}


def _restricted_charge(text: str) -> dict:
    """An exemption for one group or charge does not make the whole event free."""
    if not re.search(r"\b(?:free|no registration fees?)\b", text, re.I):
        return {}
    match = STUDENT_WAIVER.search(text) or MANDATORY_SERVICE.search(text)
    conflict = {"fee": "", "source_conflicts": ["Cannot verify the charge accompanying a fee exemption."]}
    if not match:
        if re.search(_STUDENT_TARIFF, text, re.I):
            return conflict
        if re.search(_FREE_REGISTRATION, text, re.I) and (
            _CONFIRMATION_PAYMENT.search(text) or re.search(rf"\b{_SERVICE} fee {_MUST_PAY}\b", text, re.I)
        ):
            return conflict
        return {}
    price = match["price"]
    currency = _fee_currency(price)
    amount = _parse_amount(re.sub(r"[^\d.,]", "", price))
    if not amount or not currency or price.startswith("$") or price.endswith("$"):
        return conflict
    outside = text[:match.start()] + " " + text[match.end():]
    if match.re is MANDATORY_SERVICE:
        # A confirmation instruction can repeat the same bill in symbol notation.
        # It is neither an extra fee nor authority to ignore a different amount.
        if payment := _CONFIRMATION_PAYMENT.search(outside):
            if (payment["service"].lower() != match["service"].lower()
                    or _fee_currency(payment["price"]) != currency
                    or _parse_amount(re.sub(r"[^\d.,]", "", payment["price"])) != amount):
                return conflict
            outside = outside[:payment.start()] + " " + outside[payment.end():]
        if re.search(r"\b(?:optional|only|unless|if|deposit|refund|previous|last year)\b|" + _COUNTRY_PRICE,
                     match["context"], re.I):
            return conflict
    if re.search(_COUNTRY_PRICE, _without_other_payments(outside), re.I):
        return conflict
    return {"fee": price, "fee_evidence": match[0]}


def required_participant_fee(text: str, *, start: date | None = None) -> dict:
    """Use a complete payment instruction before loose fee headings or table cells."""
    if charge := _itemized_charge(text, start) or _restricted_charge(text):
        return charge
    # A rate without an exchange reference cannot be treated as an unstated price.
    vat = re.search(r"\bPricing VAT Incl\.?\s*=\s*(R\s*\d[\d,]*\.\d{2})\b", text, re.I)
    if vat:
        return {"fee": vat[1], "fee_evidence": vat[0],
                "source_conflicts": ["Listed price has no verified currency conversion."]}
    # Match a label only if the later payment instructions confirm the same
    # charge for training and board. Do not price a deposit or a nightly rate.
    package = re.search(rf"\bFee ({_COUNTRY_PRICE}) [–-] full board and lodging for (\d+) nights?, training\b",
                        text, re.I)
    if package:
        instructions = list(re.finditer(
            rf"\bcontribution fee of ({_COUNTRY_PRICE}) covering full accommodation and meals "
            r"for \d+ days? / (\d+) nights?, plus training\b[^.]{0,100}\.", text, re.I,
        ))
        if len(instructions) != 1 or instructions[0].groups() != package.groups():
            return {"fee": "", "source_conflicts": ["Unconfirmed course package price."]}
        return {"fee": package[1], "fee_evidence": instructions[0][0]}
    deposit = re.search(r"\b(?:non-refundable )?application fee of (?:[$€£]|USD |EUR |GBP )[\d,]+"
                        r"\. For tuition and housing information, see [^.]{2,110}\.", text, re.I)
    if deposit:
        return {"fee": "", "fee_evidence": deposit[0],
                "source_conflicts": ["Only the application fee is quoted. Confirm tuition separately."]}
    # A short fee heading can run straight into the academic credit count.
    # Prefer the complete registration statement when both amounts agree.
    headline = re.search(rf"\bFee:\s*({_PRICE}), including tuition[^.;]{{0,120}}\bCredits?:", text, re.I)
    if headline:
        terms = list(re.finditer(
            rf"\b(?:The )?registration fees? (?:are|is) ({_PRICE}), covering tuition\b[^.;]{{0,180}}\.", text, re.I,
        ))
        if terms:
            prices = re.findall(_COUNTRY_PRICE, _without_other_payments(text), re.I)
            if (len(terms) != 1 or prices != [headline[1], headline[1]] or terms[0][1] != headline[1]
                    or _free_participation_fee(text)):
                return {"fee": "", "fee_evidence": terms[0][0],
                        "source_conflicts": ["Inconsistent registration charges in the programme description."]}
            return {"fee": headline[1], "fee_evidence": terms[0][0]}
    # A concession must not become the general fee. Preserve its audience
    # and use the regular rate for the financial access check.
    if ((label := re.search(_STUDENT_LABEL, text, re.I))
            and re.search(r"\ball other participants\b", text[label.end():], re.I)):
        match = _STUDENT_TIERS.match(text, label.start())
        conflict = {"fee": "", "fee_eur": None, "fee_evidence": (match or label)[0],
                    "source_conflicts": ["Cannot verify a single pair of student and ordinary fees."]}
        if not match:
            return conflict
        rates = [match["student"], match["ordinary"]]
        currency = _fee_currency(rates[0])
        amounts = [re.search(r"\d+(?:[.,]\d+)*", token)[0] for token in rates]
        reduced, regular = map(_parse_amount, amounts)
        boundary = re.match(r"$|\.(?:\s|$)|\s+(?:the (?:registration|participation) fee includes|application deadline)\b",
                            text[match.end():], re.I)
        if (not boundary or not currency or currency != _fee_currency(rates[1])
                or any(t.startswith("$") or t.endswith("$") for t in rates)
                or not reduced or not regular or reduced > regular or len(re.findall(_COUNTRY_PRICE, text, re.I)) != 2
                or len(re.findall(r"\ball other participants\b", text, re.I)) != 1
                or _free_participation_fee(text)
                or re.search(r"\b(?:(?:registration|participation)(?: fees?)? (?:is |are )?free"
                             r"|(?:additional|separate|extra) tuition|tuition[^.;]{0,48}"
                             r"(?:separately|extra|not included|additional|excluded))\b", text, re.I)):
            return conflict
        fee = f"{currency} {amounts[0]} for {match['group']} / {currency} {amounts[1]} for all other participants"
        return {"fee": fee, "fee_evidence": match[0]}
    rates = list(_REQUIRED_FEE.finditer(text))
    if not rates:
        return {}
    # Do not select the first price of a multi-rate call or treat it as free.
    price = rates[0][1]
    if (any(r[1] != price for r in rates) or _free_participation_fee(text)
            or any(m["price"] != price for m in _PARTICIPATION_CHARGE.finditer(text))):
        return {"fee": "", "source_conflicts": ["Conflicting mandatory participation charges."]}
    return {"fee": price, "fee_evidence": rates[0][0]}


def _extract_fee(text: str) -> str:
    if charge := _itemized_charge(text) or _restricted_charge(text):
        return charge["fee"]
    # Normalize a common spelled-out currency before applying the existing
    # amount grammars (for example, "1,000 Euro").
    text = re.sub(r"\beuros?\b", "EUR", text, flags=re.IGNORECASE)
    prices = _labelled_prices(text)
    if prices:
        return prices[0]
    free = _free_participation_fee(text)
    if free:
        return free
    text = _without_other_payments(text)
    contribution = first_match(
        text,
        [
            r"required to pay a contribution of\s+((?:(?:EUR|USD|GBP|CHF|CNY|RMB|JPY|INR|KRW|SGD|AUD|CAD)|[€$£])\s?\d[\d ,.]*\d?|\d[\d ,.]*\d?\s?(?:EUR|USD|GBP|CHF|CNY|RMB|JPY|INR|KRW|SGD|AUD|CAD|€|\$|£))",
        ],
    )
    if contribution:
        return contribution
    course_table_fee = _course_fee_table_fee(text)
    if course_table_fee:
        return course_table_fee
    participant_fee = _participant_fee(text)
    if participant_fee:
        return participant_fee
    # An earlier "tuition fee payment" milestone can precede the actual
    # price. Prefer an explicit statement over a loose label in that case.
    stated = re.findall(r"\bregistration fees? (?:are|is) "
                        rf"({_PRICE})(?=, covering tuition\b)", text, re.I)
    if len(stated) == 1 and len(re.findall(_PRICE, text, re.I)) == 1:
        return stated[0]
    paid = first_match(
        text,
        [
            # A full stop within a price is a thousands or decimal separator,
            # not the end of the fee clause (e.g. €3.200 or 85.50 EUR).
            r"\b(?:registration fees?|participation fees?|tuition fees?|course fees?|fees?|costs?)\b"
            r"(?!\s*/\s*terms\b|\s+to (?:them|the participants)\b)[:\s-]+"
            r"((?:[^.;\n]|(?<=\d)\.(?=\d)){1,100})",
            r"((?:(?:EUR|USD|GBP|CHF|CNY|RMB|JPY|INR|KRW|SGD|AUD|CAD)|[€$£])\s?\d[\d ,.]*\d\s+(?:registration|participation|tuition|course)?\s*(?:fees?|costs?))",
            r"(\d[\d ,.]*\d?\s?(?:EUR|USD|GBP|CHF|CNY|RMB|JPY|INR|KRW|SGD|AUD|CAD|€|\$|£)\s+(?:registration|participation|tuition|course)?\s*(?:fees?|costs?))",
        ],
    )
    # A real participant fee always carries an amount. A digitless match such as
    # "costs related to the workshop are covered" is organiser-covered funding,
    # not a fee, so it must not be reported as one.
    # A fee-section link can run directly into the next deadline heading.
    # A calendar year there is not a price. Leave the field open for a
    # separately verified fee page, without hiding a stated currency.
    if paid and not _fee_currency(paid) and re.match(
        r"^(?:(?:tuition|registration|course|participation) fees? )?(?:and payment )?"
        r"(?:application|registration) deadline\b", paid, re.I,
    ):
        return ""
    if paid and not _fee_currency(paid) and re.fullmatch(r"for the [^.;]{2,70} School", paid, re.I):
        # A year in the school name following a fee disclaimer is not an amount.
        return ""
    if paid and not re.search(r"\d", paid):
        return ""
    if paid:
        paid = re.sub(r"^is\s+", "", clean_space(paid), flags=re.IGNORECASE)
        # Flattened fee cards often start a new, unpunctuated section after
        # the included costs. Its application year is not a second amount.
        paid = re.split(r"(?<=\))\s+(?=applications?\b|questions?\b)", paid, maxsplit=1, flags=re.I)[0]
        paid = paid.rstrip(" .;,")
    return paid


def _free_participation_fee(text: str) -> str:
    """Return a zero-fee claim only when it refers to the programme itself.

    Generic page chrome often says that creating an account or using a service
    is "free of charge". Treating that as a course fee previously promoted an
    expensive IEEE school as a free opportunity.
    """
    explicit = first_match(
        text,
        [
            r"\b(no (?:registration|participation|tuition|course) fees?)\b",
            r"\b(participation is free)\b",
            r"\b(there (?:is|are) no (?:registration|participation|tuition|course) fees?)\b",
        ],
    )
    if explicit:
        return explicit
    for match in re.finditer(r"\bfree of charge\b", text, flags=re.IGNORECASE):
        context = text[max(0, match.start() - 100):min(len(text), match.end() + 100)]
        if re.search(r"\b(?:accommodation|housing|lodging|meals?|lunch|dinner)\s+"
                     r"(?:(?:is|are|will be|provided|offered)\s+)*"
                     r"(?:to (?:the |all |accepted |selected )?(?:students|participants|attendees)\s+)?$",
                     text[max(0, match.start() - 100):match.start()], re.I):
            continue
        if re.search(r"\b(account|profile|membership|sign[ -]?up|login|website access)\b", context, re.IGNORECASE):
            continue
        if re.search(
            r"\b(course|school|programme|program|workshop|training|participation|registration|tuition|attendance)\b",
            context,
            re.IGNORECASE,
        ):
            return match.group(0)
    return ""


def _course_fee_table_fee(text: str) -> str:
    block_match = re.search(
        r"\bcourse fees?\b(.{0,900}?)(?:\bapplication\b|\bcontact information\b|\bfacts\s*&\s*figures\b|$)",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not block_match:
        return ""
    block = block_match.group(1)
    tokens = re.findall(
        r"(?:EUR|USD|GBP|CHF|CNY|RMB|JPY|INR|KRW|SGD|AUD|CAD|€|\$|£)\s?\d[\d ,.]*\d?",
        block,
        flags=re.IGNORECASE,
    )
    fees: list[tuple[float, str]] = []
    for token in tokens:
        fee = clean_space(token)
        amount = _fee_to_eur(fee, _IDENTITY_RATES)
        if amount is not None and amount >= 20:
            if len(tokens) == 1 and (tax := re.search(re.escape(token) + r"\s*\(incl\.\s*(?:GST|VAT)\)", block, re.I)):
                fee = clean_space(tax[0])
            fees.append((amount, fee))
    if not fees:
        return ""
    return min(fees, key=lambda item: item[0])[1]


def _participant_fee(text: str) -> str:
    """Lowest clearly participant-facing academic/student fee, ignoring housing."""
    patterns = [
        r"(?:student|students|master'?s?|msc|phd|doctoral)[^.\n]{0,60}?((?:EUR|USD|GBP|CHF|CNY|RMB|JPY|INR|KRW|SGD|AUD|CAD|€|\$|£)\s?\d[\d ,.]*\d?|\d[\d ,.]*\d?\s?(?:EUR|USD|GBP|CHF|CNY|RMB|JPY|INR|KRW|SGD|AUD|CAD|€|\$|£))",
        r"(?:student|post-?doc|academic)[ -]+registration[^.\n]{0,40}?((?:EUR|USD|GBP|CHF|CNY|RMB|JPY|INR|KRW|SGD|AUD|CAD|€|\$|£)\s?\d[\d ,.]*\d?|\d[\d ,.]*\d?\s?(?:EUR|USD|GBP|CHF|CNY|RMB|JPY|INR|KRW|SGD|AUD|CAD|€|\$|£))",
    ]
    fees: list[tuple[float, str]] = []
    for pattern in patterns:
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            context = text[max(0, match.start() - 80): match.end() + 40].lower()
            if any(word in context for word in ("room", "board", "housing", "accommodation", "hotel")):
                continue
            fee = clean_space(match.group(1)).rstrip(" .;,")
            amount = _fee_to_eur(fee, _IDENTITY_RATES)
            # Fee tables often have a first column like "1 course"; a regex can
            # accidentally capture "1 €" from "1 € 210,00". That is a row label,
            # not a participant fee.
            if amount is not None and amount >= 20:
                fees.append((amount, fee))
    if not fees:
        return ""
    return min(fees, key=lambda item: item[0])[1]


def _fee_to_eur(fee: str, profile: dict) -> float | None:
    if not fee:
        return None
    fee = re.sub(r"\beuros?\b", "EUR", fee, flags=re.IGNORECASE)
    if re.search(r"\bfree of charge\b|\bno (?:registration|participation|tuition|course) fees?\b|\bparticipation is free\b", fee, re.IGNORECASE):
        return 0.0
    prices = _labelled_prices(fee)
    if prices:
        # Use the explicitly named student/academic price when available.
        # A separate educational discount does not replace the full price.
        fee = prices[1][0][1]
    else:
        fee = _without_other_payments(fee)

    currency = _fee_currency(fee)
    if currency is None:
        return None

    rates = profile.get("financial_access", {}).get("approximate_currency_to_eur", {})
    rate = rates.get(currency)
    if rate is None and currency == "RMB":
        rate = rates.get("CNY")
    if rate is None:
        return None

    amounts = [_parse_amount(value) for value in re.findall(r"\d[\d ,.]*\d|\d", fee)]
    valid_amounts = [amount for amount in amounts if amount is not None]
    if not valid_amounts:
        return None
    return round(max(valid_amounts) * float(rate), 2)


def _fee_currency(fee: str) -> str | None:
    # A digit can immediately follow the code in e.g. SGD2,725.00.
    code = re.search(r"\b(" + "|".join(sorted(SUPPORTED_FEE_CURRENCIES)) + r")(?=\b|\d)", fee, re.IGNORECASE)
    if code:
        return code.group(1).upper()
    if "€" in fee:
        return "EUR"
    if "£" in fee:
        return "GBP"
    if "$" in fee:
        return "USD"
    return None


def _parse_amount(value: str) -> float | None:
    compact = value.replace(" ", "")
    if not compact:
        return None
    if "," in compact and "." in compact:
        decimal_separator = "," if compact.rfind(",") > compact.rfind(".") else "."
        thousands_separator = "." if decimal_separator == "," else ","
        compact = compact.replace(thousands_separator, "").replace(decimal_separator, ".")
    elif "," in compact:
        compact = compact.replace(",", "" if len(compact.rsplit(",", 1)[1]) == 3 else ".")
    elif "." in compact and len(compact.rsplit(".", 1)[1]) == 3:
        compact = compact.replace(".", "")
    try:
        return float(compact)
    except ValueError:
        return None
