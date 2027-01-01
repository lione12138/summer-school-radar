"""Normalize financial semantics without changing source facts or fee amounts.

An offer of support is different from guaranteed coverage. Recompute this
projection after merging/advisory edits rather than persisting stale decisions.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import re
from typing import TYPE_CHECKING

from .affiliate_fees import PARTNER_EXEMPTION, STUDENT_BURSARY, affiliate_prices, registered_prices
from .detail_content import edition_sections
from .residential_costs import shared_airfare
from .fee_extraction import MANDATORY_SERVICE, STUDENT_WAIVER, _fee_currency, _labelled_prices, _parse_amount, _restricted_charge
from .stipend_terms import STATION_HOUSING, stipend_terms
from .financial_evidence import (
    ABSTRACT_AWARD,
    AWARD_RESTRICTION, FREE_PARTICIPATION, FREE_WITH_OWN_COSTS, MIXED_BOARD_OFFER, PARTICIPANT_PRICE,
    PARTICIPANT_FARE, RESIDENTIAL_PRICE, SELF_PAID_TRAVEL,
    COHORT_STIPEND, COHORT_TRAVEL, PARTNER_WAIVER, RESEARCH_STAY_AWARD, SCHOLAR_HOUSING, SCHOLAR_TRAVEL, STUDENT_EXEMPTION,
    RESIDENTIAL_STIPEND, benefit_facts, benefit_status, dated_stipend, verified_student_rates,
)

if TYPE_CHECKING:
    from .models import Candidate


@dataclass(frozen=True, slots=True)
class FeeOption:
    amount: float
    currency: str
    conditions: str


@dataclass(frozen=True, slots=True)
class FinancialTerms:
    participation_fee: str
    fee_eur: float | None
    fee_status: str  # stated / provisional / unknown
    support_status: str  # offered / conditional / not_offered / conflicting / unknown
    support_scope: str
    accommodation: str  # included / included_except_weekends / covered / conditional / not_covered / conflicting / unknown
    meals: str  # same as accommodation, plus lunch_included
    travel_support: str  # conditional / offered / not_covered / conflicting / unknown
    cost_status: str  # free / paid / unknown; low-fee depends on the profile
    fee_options: tuple[FeeOption, ...]

    def public_dict(self) -> dict:
        return asdict(self)


_CONDITIONAL = re.compile(
    r"\b(?:may|might|possible|possibly|limited|competitive|conditional|selected participants|"
    r"eligible|when selected by|not guaranteed|subject to|if they meet|depending on financial need|"
    r"demonstrating financial need|needs?[- ]based|will (?:also )?be considered|"
    r"on merit and need|awarded on merit|apply for (?:a |the )?(?:travel |fee |tuition )?"
    r"(?:grants?|scholarships?|waivers?|bursar(?:y|ies)))\b|可能な場合", re.I,
)
_SEPARATE_AWARD = re.compile(
    r"(?:^|[.;]\s+)(?:(?:a|the|small|competitive|limited|registration) ){0,3}"
    r"(?:fee waivers?|tuition waivers?|access fund) (?:is|are|will be) (?:offered|available|provided)\b"
    r"|^When selected by [^.]{2,80}, the tuition fee is paid by your doctoral school\.", re.I,
)
_SUPPORT_REFERRAL = re.compile(
    r"\b(?:see|refer to|visit|consult)\b[^.]{0,100}\b(?:support page|funding page|"
    r"website|information on (?:available )?(?:waivers?|fee waivers?|grants?|scholarships?))\b", re.I,
)
# A list of outside grant administrators is not an award to admitted students.
# Match the complete referral so a separate promise of support still counts.
_EXTERNAL_TRAVEL_GRANTS = re.compile(
    r"(?:(?![^.;!?]*\bguaranteed\b)[^.;!?]{0,400}\bapplications? (?:via|through) (?:this |the )?form\b[^.;!?]{0,150} )?"
    r"(?:the )?travel grants are funded and administered exclusively by the organi[sz]ations listed\.?", re.I,
)

_CURRENCY = r'EUR|USD|GBP|CHF|CNY|RMB|JPY|INR|KRW|SGD|AUD|CAD'
_STIPEND_USE = re.compile(
    rf"\bA stipend of (?:{_CURRENCY}|[€$£])\s?[1-9][\d,]* will be provided and may be used at your discretion for\b",
    re.I,
)
_SEPARATE_TRAVEL_CLAIM = re.compile(
    r"Non-local (?:Scholars|students|participants) may claim up to [€$£]\s?[1-9][\d,]* as travel expenses "
    r"for their travel to [\w -]{2,60}\. To receive the reimbursement of travel expenses, "
    r"students will need to provide original receipts and validated boarding passes\.", re.I,
)
_LIVING_STIPEND = re.compile(
    r"\b(?:Scholars|students|participants) will receive a (?:total )?stipend of [€$£]\s?[1-9][\d,]* "
    r"to cover living expenses\.$", re.I,
)
_SUMMER_STIPEND = re.compile(
    r"All participants will receive a (\$[1-9][\d,]*) stipend for the summer, plus a "
    r"stipend for travel, housing, and food allowance\."
)
_PACKAGE_LIMIT = re.compile(
    r"\b(?:not|except|excluding|excluded|optional|extra|additional|only|without|unavailable|limited)\b", re.I,
)
_MONEY = re.compile(
    rf'(?:(?P<prefix>{_CURRENCY})\s*(?P<after>\d[\d,.]*)|'
    rf'(?P<before>\d[\d,.]*)\s*(?P<suffix>{_CURRENCY}))\b', re.I,
)
_OWN_COSTS = re.compile(
    r"\bparticipants are responsible for (?:arranging and )?covering their accommodation, "
    r"travel(?: to and from [\w '-]{2,80})?,? and meals(?: throughout the program(?:me)?)?\.", re.I,
)


def fee_options(fee: str) -> tuple[FeeOption, ...]:
    """Parse only the participant fee field, never amounts from award evidence."""
    combined = re.fullmatch(r"Course fee ([1-9]\d{0,4}) EUR \+ application fee of ([1-9]\d{0,3}) EUR", fee)
    if combined:
        return (FeeOption(float(combined[1]) + float(combined[2]), "EUR", fee),)
    if re.match(r"^Early bird until \d+ \w+ [–-] \d+ EUR Standard fee from ", fee, re.I):
        offers = []
        group = ""
        for match in re.finditer(
            r"(?:Tuition fee for ([^:]{2,100}): )?((?:Early bird until|Standard fee from) \d+ \w+) "
            r"[–-] (\d+) EUR\b", fee, re.I,
        ):
            group = match[1] or group
            offers.append(FeeOption(float(match[3]), "EUR", " ".join(filter(None, (group, match[2])))))
        if len(offers) in (2, 4):
            return tuple(offers)
    prices = _labelled_prices(fee)
    if prices:
        return tuple(
            FeeOption(amount, currency, label.casefold())
            for label, token in prices[1]
            if (currency := _fee_currency(token))
            and (amount := _parse_amount(re.sub(r"^[^\d]+|[^\d]+$", "", token))) is not None
        )
    # Normalize only the local parsing copy, preserving the quoted fee.
    fee = re.sub(r'\b(USD|CAD|AUD|SGD)\s*\$\s*(?=\d)', r'\1 ', fee, flags=re.I)
    matches = list(_MONEY.finditer(fee))
    options = []
    for index, match in enumerate(matches):
        amount = _parse_amount(match['after'] or match['before'])
        if amount is None:
            continue
        end = matches[index+1].start() if index+1 < len(matches) else len(fee)
        conditions = fee[match.end():end].strip(' ;/')
        options.append(FeeOption(amount, (match['prefix'] or match['suffix']).upper(), conditions))
    return tuple(options)


def _broad_restriction(support: str) -> bool:
    """A condition attached specifically to travel does not limit separate housing."""
    for clause in re.split(r"(?<=[.!?;])\s+", support):
        if AWARD_RESTRICTION.search(clause) and not re.search(
            r"\btravel (?:grants?|funding|support|bursar(?:y|ies))\b", clause, re.I,
        ):
            return True
    return False


def paid_room_and_board(candidate: Candidate) -> str:
    """Read only a fee's own coverage clause. Keep paid services separate from grants."""
    if (not candidate.fee or not candidate.fee_eur or candidate.funding_available is True
            or candidate.funding_evidence or candidate.funding_scope or candidate.funding_type):
        return ""
    prefix, separator, details = candidate.fee_evidence.partition(candidate.fee)
    if not separator:
        return ""
    # A mandatory charge specifically for lodging and meals says nothing
    # about tuition, travel or a grant. Require the quoted price to agree.
    if (prefix == "A contribution of " and details == " is charged for lodging and meals."
            and (price := re.fullmatch(r"([1-9]\d{0,5}) (?:Euro|EUR)", candidate.fee))
            and int(price[1]) == candidate.fee_eur):
        return "lodging_charge"
    coverage, excluded, remainder = details.lower().partition("weekend accommodation and meals are not included")
    if (not prefix and excluded and remainder.strip() == "."
            and coverage.startswith(" this all-inclusive price covers: accommodation, meals,")
            and not _PACKAGE_LIMIT.search(coverage)):
        return "included_except_weekends"
    # Check-out dates can depend on participation in an optional conference.
    coverage = re.sub(r" \(check-in [^()]{1,200}\)\.", ",", details.lower(), count=1)
    if (prefix.endswith(" is ") and not _PACKAGE_LIMIT.search(coverage)
            and coverage.lstrip().startswith(". what the registration fee covers: accommodation, meals")
            and re.search(r"\btravel costs(?:, including [^.]{1,140},)? must be covered by the participants\b", coverage)):
        return "included"
    return ""


def _lunch_without_lodging(candidate: Candidate) -> bool:
    """A paid lunch and an optional accommodation arrangement do not establish full board."""
    quote = getattr(candidate, "fee_evidence", "")
    price = PARTICIPANT_PRICE.match(quote)
    if not price or price["price"] != candidate.fee or int(candidate.fee[1:]) != candidate.fee_eur:
        return False
    terms = quote[price.end():]
    return bool(re.fullmatch(
        r" which includes lunch\b[^.;]{0,125}\. Accommodation is not included"
        r"(?: but can be arranged [^.;]{1,130})?\.", terms, re.I,
    ) and not _PACKAGE_LIMIT.search(terms.partition(".")[0]))


def financial_terms(candidate: Candidate) -> FinancialTerms:
    # Scope is normalized from evidence by adapters / validated AI. Include both
    # so that dropping 'may' from a scope cannot override the original evidence.
    support = f"{candidate.funding_evidence} {candidate.funding_scope}".strip()
    conditions = support
    # Only ignore a spending choice attached to an explicit stipend promise.
    # Any separate uncertainty about receiving the award must remain visible.
    if _STIPEND_USE.search(candidate.funding_evidence):
        conditions = _STIPEND_USE.sub("", conditions)
        conditions = re.sub(r"\bmay require commuting by train\.", "", conditions, flags=re.I)
    capped_travel = (candidate.funding_available is True
                     and _SEPARATE_TRAVEL_CLAIM.fullmatch(candidate.funding_scope)
                     and _LIVING_STIPEND.search(candidate.funding_evidence))
    if capped_travel:
        conditions = candidate.funding_evidence
    # "May include" lists housing options for an already promised allowance.
    if "Housing may include" in candidate.funding_scope and STATION_HOUSING.fullmatch(candidate.funding_scope):
        conditions = candidate.funding_evidence
    if candidate.funding_available is False:
        status = 'not_offered'
    elif candidate.funding_available is not True or not candidate.funding_evidence.strip():
        status = 'unknown'
    elif (_CONDITIONAL.search(conditions) or _EXTERNAL_TRAVEL_GRANTS.fullmatch(candidate.funding_evidence.strip())
          or candidate.funding_evidence.strip() == STUDENT_BURSARY):
        status = 'conditional'
    elif _SUPPORT_REFERRAL.search(candidate.funding_evidence):
        status = 'unknown'
    elif AWARD_RESTRICTION.search(support):
        status = 'conditional'
    else:
        status = 'offered'
    fee_status = 'stated' if candidate.fee or candidate.fee_eur is not None else 'unknown'
    if re.search(r'to be confirmed|provisional|tentative|subject to change', candidate.fee, re.I):
        fee_status = 'provisional'
    included = re.search(r'(?<!not )\b(?:includes?|encompass|the fee covers)\s+(.+?)(?:but not|not including|excluding|does not include|excludes?|[.;]|$)', candidate.fee, re.I)
    included_text = included[1] if included else ''
    if 'meals and accommodation require no additional payment' in candidate.fee:
        included_text = 'meals and accommodation'
    # Read benefit facts from the original evidence, not an optimistic summary.
    facts = benefit_facts(candidate.funding_evidence)
    # Older captures keep a participant's out-of-pocket cost only in the
    # scope. It can limit an offer, but cannot substantiate a new award.
    if (SELF_PAID_TRAVEL.search(candidate.funding_scope)
            and not SELF_PAID_TRAVEL.search(candidate.funding_evidence)):
        facts += tuple(f for f in benefit_facts(candidate.funding_scope)
                       if f.benefit == 'travel' and f.status == 'not_covered')
    if "Local living expenses (such as meals and local transportation) are not covered" in candidate.funding_scope:
        facts += tuple(f for f in benefit_facts(candidate.funding_scope)
                       if f.benefit == 'meals' and f.status == 'not_covered')
    accommodation = benefit_status(facts, 'accommodation')
    meals = benefit_status(facts, 'meals')
    travel = benefit_status(facts, 'travel')
    if travel == "unknown" and (capped_travel or (
            status == "conditional" and candidate.funding_evidence == STUDENT_BURSARY
            and candidate.funding_scope in ("", STUDENT_BURSARY))):
        travel = "conditional"
    if (status == "offered" and accommodation == "covered" and travel == "unknown"
            and (housing := SCHOLAR_HOUSING.match(candidate.funding_evidence))
            and (claim := SCHOLAR_TRAVEL.fullmatch(candidate.funding_scope))
            and housing["city"] == claim["city"]):
        travel = "conditional"
    # Scope can restrict one benefit without making every award competitive.
    # Only the travel reimbursement is capped. Room type depends on
    # availability, whereas the stipend and housing are explicitly included.
    if (status == "conditional" and not candidate.funding_scope and not candidate.fee and candidate.fee_eur is None
            and RESIDENTIAL_STIPEND.fullmatch(candidate.funding_evidence)
            and getattr(candidate, "mode", "") == "in-person" and "stipend" in getattr(candidate, "funding_type", ())
            and re.fullmatch(r"https://etap\.nsf\.gov/award/\d+/opportunity/\d+/?",
                             getattr(candidate, "application_link", ""))):
        status, accommodation, travel = "offered", "covered", "conditional"
    if (status == "conditional" and _SUMMER_STIPEND.fullmatch(candidate.funding_evidence)
            and re.fullmatch(r"The program covers the cost of the housing; however, participants whose "
                             r"home permanent address (?:is|are) within a \d+-mile radius of the "
                             r"[\w -]+ campus may not qualify for on-campus housing\.", candidate.funding_scope)):
        status, accommodation = "offered", "conditional"
    if re.search(r"\bTravel costs are the participants['’] responsibility\.", candidate.fee, re.I) and travel == "unknown":
        travel = "not_covered"
    # A separately guaranteed housing benefit can coexist with competitive
    # travel support. A limitation applying to the entire award still wins.
    if (accommodation == 'covered' and travel == 'conditional' and candidate.funding_available is True
            and not _broad_restriction(support)
            and any(fact.benefit == "accommodation"
                    and not _CONDITIONAL.search(fact.evidence) for fact in facts)
            and not re.search(r"\b(?:limited (?:awards|grants|places)|limited number|"
                              r"only (?:selected|eligible)|competitive (?:awards|grants))\b", support, re.I)):
        status = 'offered'
    if status == 'conditional':
        if accommodation == 'covered':
            accommodation = 'conditional'
        if meals == 'covered':
            meals = 'conditional'
    # A conditional waiver or access fund can coexist with self-paid travel.
    if (candidate.funding_available is True and facts
            and all(fact.status in {'not_covered', 'unknown'} for fact in facts)
            and not (status == 'conditional' and _SEPARATE_AWARD.search(candidate.funding_evidence))):
        status = 'conflicting' if any(fact.status == 'not_covered' for fact in facts) else 'unknown'
    if 'conflicting' in {accommodation, meals, travel}:
        status = 'unknown'
    if candidate.funding_available is not True or (status == 'unknown' and _SUPPORT_REFERRAL.search(candidate.funding_evidence)):
        accommodation = meals = 'unknown'
        # Absence of support does not say who pays. Preserve an explicit payer.
        if travel != 'not_covered' or not SELF_PAID_TRAVEL.search(support):
            travel = 'unknown'
    if participant_travel_costs(candidate):
        accommodation = travel = 'not_covered'
        if includes_lunch_and_excursions(candidate):
            meals = 'lunch_included'
    if candidate.funding_available is False and _OWN_COSTS.search(candidate.funding_evidence):
        accommodation = travel = meals = 'not_covered'
    if accommodation == meals == "unknown" and _lunch_without_lodging(candidate):
        accommodation, meals = "not_covered", "lunch_included"
    if (candidate.fee_eur and candidate.fee_eur > 0 and accommodation == travel == "unknown"
            and (price := RESIDENTIAL_PRICE.match(getattr(candidate, "fee_evidence", "")))
            and price["price"] == candidate.fee and (fare := PARTICIPANT_FARE.search(candidate.fee_evidence))
            and fare["city"] == getattr(candidate, "location", "") and fare.end() == len(candidate.fee_evidence)
            and not _PACKAGE_LIMIT.search(candidate.fee_evidence)):
        accommodation, travel = "included", "not_covered"
    if affiliate_prices(candidate):
        meals = 'lunch_included'
        if PARTNER_EXEMPTION.fullmatch(candidate.fee_evidence):
            accommodation = travel = "not_covered"
    package = paid_room_and_board(candidate)
    if package:
        accommodation = meals = "included" if package == "lodging_charge" else package
        if package == "included":
            travel = "not_covered"
    if travel == 'covered':
        travel = 'conditional' if status == 'conditional' else 'offered'
    if award := stipend_terms(candidate):
        # The amount is payable to participants. Only its split between pay
        # and reimbursements varies. Require the complete, matched quotation.
        if status == "conditional" and award.variable_composition:
            status = "offered"
        if accommodation == "unknown":
            accommodation = award.accommodation
        if meals == "unknown":
            meals = award.meals
        if travel == "unknown":
            travel = award.travel
    return FinancialTerms(
        candidate.fee, candidate.fee_eur, fee_status, status, candidate.funding_scope,
        'included' if re.search(r'accommodation', included_text, re.I) else accommodation,
        'included' if re.search(r'meals|full board', included_text, re.I) else meals,
        travel,
        'free' if candidate.fee_eur == 0 else 'paid' if candidate.fee_eur is not None and candidate.fee_eur > 0 else 'unknown',
        fee_options(candidate.fee),
    )


def residential_summary(candidate: Candidate) -> tuple[str, str] | None:
    """Keep personal costs alongside any housing and travel support."""
    if split := shared_airfare(candidate):
        return split.summary
    if (candidate.fee and candidate.fee_eur is None and candidate.deadline_status == "open"
            and not candidate.is_past and candidate.detail_sections
            and any(s.get("check") == "project_costs" for s in edition_sections(candidate))):
        return ("Course fee covered by the projects · Travel and accommodation at your expense",
                "项目承担课程费 · 差旅和住宿自理")
    if candidate.fee or candidate.fee_eur is not None or candidate.funding_available is not True:
        return None
    quote, scope = candidate.funding_evidence, candidate.funding_scope
    if (housing := SCHOLAR_HOUSING.match(quote)) and (claim := SCHOLAR_TRAVEL.fullmatch(scope)):
        city, cap = claim["city"], claim["cap"]
        if (city == housing["city"] and quote.endswith("will receive a stipend in line with the national minimum wage requirements.")
                and financial_terms(candidate).support_status == "offered"):
            return (
                f"Stipend and free college housing · Scholars normally living outside {city} can claim up to {cap} "
                f"for travel from home to {city} with receipts",
                f"提供津贴及免费学院住宿 · 通常居住在 {city} 以外的学生可凭票报销前往当地的交通费，最高 {cap}",
            )
    if (award := RESEARCH_STAY_AWARD.fullmatch(quote)) and candidate.flexible_research_dates:
        if ("meals and local transportation) are not covered" in scope and "Insurance costs are not reimbursed" in scope
                and financial_terms(candidate).support_status == "offered"):
            return (
                f"Housing covered · Travel to {award['country']} reimbursed · Meals, local transport and insurance at your expense",
                "提供住宿并报销前往项目所在国的交通费 · 餐食、当地交通及保险自理",
            )
    from .award_summary import award_summary
    return award_summary(candidate)


def recommendation_funding(candidate: Candidate) -> bool:
    """Conditional awards alone do not qualify a course as funded."""
    return financial_terms(candidate).support_status == 'offered'


def _waiver_note(candidate: Candidate) -> tuple[str, str] | None:
    """Display the quoted nonzero charge alongside the precise exemption."""
    if not candidate.fee_eur or candidate.fee_eur < 0 or candidate.source_conflicts:
        return None
    quote = candidate.fee_evidence
    match = STUDENT_WAIVER.fullmatch(quote) or MANDATORY_SERVICE.fullmatch(quote)
    if not match or candidate.fee != match["price"] or not _restricted_charge(quote)["fee"]:
        return None
    amount = _parse_amount(re.sub(r"[^\d.,]", "", candidate.fee))
    if not amount or (_fee_currency(candidate.fee) == "EUR" and amount != candidate.fee_eur):
        return None
    if match.re is MANDATORY_SERVICE:
        service = match["service"].lower()
        zh = {"lunch": "午餐", "meal": "餐", "materials": "材料"}[service]
        return (f"Free registration · Mandatory {service} fee {candidate.fee}",
                f"免注册费 · 须付{zh}费 {candidate.fee}")
    group = match["students"].lower().removesuffix(" students")
    labels = {"students": "学生", "undergraduate": "本科生", "postgraduate": "研究生",
              "3rd year bsc": "本科三年级学生", "msc": "硕士生", "phd": "博士生", "doctoral": "博士生"}
    parts = re.split(r", (?:and )?| and ", group)
    students = "、".join(labels[s] for s in parts) if all(s in labels for s in parts) else match["students"]
    payers = match["payers"].lower()
    paying = {"postdoc": "博士后", "postdocs": "博士后", "postdoc and non-academic": "博士后及非学术人员",
              "postdocs and non-academic": "博士后及非学术人员", "non-students": "非学生"}.get(payers, "其他参加者")
    payers_en = "Postdocs and non-academic participants" if "non-academic" in payers else match["payers"]
    return (f"Free for eligible {match['students']} · {payers_en} {candidate.fee}",
            f"符合条件的{students}免课费 · {paying} {candidate.fee}")


def academic_tariffs(terms: FinancialTerms, quote: str) -> tuple[str, str] | None:
    """Keep all three audiences and their verified prices in summaries and checklists."""
    options = terms.fee_options
    match = re.fullmatch(
        r"students/postdocs EUR (\d{1,6}),? academic EUR (\d{1,6}),? industry EUR (\d{1,6})", quote, re.I,
    )
    if (match and tuple(t.conditions.strip("()") for t in options) == ("students/postdocs", "academic", "industry")
            and all(t.currency == "EUR" and t.amount == int(n) > 0 for t, n in zip(options, match.groups()))
            and terms.fee_eur in {t.amount for t in options}):
        return (f"Students and postdocs €{match[1]} · Academic €{match[2]} · Industry €{match[3]}",
                f"学生及博士后 €{match[1]} · 其他学术人员 €{match[2]} · 企业人员 €{match[3]}")
    return None


def course_tariff(terms: FinancialTerms, quote: str) -> tuple[str, str] | None:
    """Read the complete tariff once for both the checklist and the summary."""
    fee, options = terms.participation_fee, terms.fee_options
    # A normalized single price may be just one row of the actual fee table.
    # Accept only a complete tariff or a fully understood continuation.
    if match := re.fullmatch(r"Academia €([1-9]\d{0,5}) PhD Student €([1-9]\d{0,5}) Industry €([1-9]\d{0,5})", quote, re.I):
        if (terms.fee_eur == int(match[1]) and
                (fee == f"€{match[1]}" or fee == quote and len(options) == 3
                 and all(o.currency == "EUR" and o.amount == int(n) for o, n in zip(options, match.groups())))):
            return (f"Academia €{match[1]} · PhD students €{match[2]} · Industry €{match[3]}",
                    f"学术人员 €{match[1]} · 博士生 €{match[2]} · 企业人员 €{match[3]}")
        return None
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
    if len(options) == 2 and (rates := re.fullmatch(
        r"Registration Fees Master’s students: €([1-9]\d{0,5}) All other participants: €([1-9]\d{0,5})", quote,
    )):
        if (fee == f"EUR {rates[1]} for Master’s students / EUR {rates[2]} for all other participants"
                and int(rates[1]) < int(rates[2]) == terms.fee_eur):
            return (f"Master’s students €{rates[1]} · All other participants €{rates[2]}",
                    f"硕士生 €{rates[1]} · 其他参加者 €{rates[2]}")
    return None


def _course_summary(c: Candidate) -> tuple[str, str] | None:
    if (not c.fee_evidence.startswith(("Academia €", "Participant Participation fee ", "Registration Fees Master"))
            or c.sessions or c.source_conflicts or not c.start_date or not c.end_date or not c.deadline
            or not c.deadline < c.start_date <= c.end_date):
        return None
    terms = financial_terms(c)
    rates = course_tariff(terms, c.fee_evidence)
    if not rates:
        return None
    if c.source_layer == "discovery":
        if (not c.discovery_verified or c.funding_available is not None or c.funding_scope or c.funding_type
                or c.funding_evidence or c.evidence_excerpts.get("fee") != c.fee_evidence
                or c.evidence_sources.get("fee") not in (c.source_url, c.application_link)
                or any(c.evidence_sources.get(k) != c.evidence_sources["fee"] for k in ("fee_eur", "fee_evidence"))):
            return None
        return rates

    if (c.source_layer != "1" or c.funding_available is not True or terms.support_status != "conditional"
            or not c.fee_evidence.startswith("Academia €")
            or not re.fullmatch(r"https://www\.embl\.org/about/info/course-and-conference-office/events/[a-z0-9-]+/", c.source_url)
            or c.evidence_excerpts.get("fee", c.fee_evidence) != c.fee_evidence
            or c.evidence_excerpts.get("funding", c.funding_evidence) != c.funding_evidence
            or any(c.evidence_sources.get(k, c.source_url) != c.source_url for k in (
                "fee", "fee_eur", "fee_evidence", "funding", "funding_available", "funding_evidence", "funding_type", "funding_scope",
            ))):
        return None
    en, zh = rates
    prefix = ("Limited financial assistance is provided by the EMBL Advanced Training Centre Corporate "
              "Partnership Programme and EMBO in the form of ")
    if (c.registry_id == "https://www.embl.org/events/" and c.application_link == c.source_url
            and c.fee == c.fee_evidence and not c.funding_scope
            and set(c.funding_type) == {"travel grant", "fee waiver", "financial support"}
            and c.funding_evidence == prefix + (
                "travel grants, childcare grants , and accessibility grants. Your place in the meeting is only "
                "confirmed by paying the registration fee, which is mandatory even when receiving a fee waiver.")):
        return (en + " · Limited travel, childcare and accessibility grants · Payment required even with a waiver",
                zh + " · 差旅、托育和无障碍补助名额有限 · 即使获减免也须先缴费确认席位")
    if (c.registry_id == c.source_url and c.funding_scope == c.funding_evidence
            and all(c.evidence_sources.get(k) == c.source_url for k in ("fee", "funding_evidence"))
            and set(c.funding_type) == {"fee waiver", "travel grant", "childcare grant"}
            and c.funding_evidence == prefix + "registration fee waivers , travel grants and childcare grants ."):
        return (en + " · Limited registration waivers, travel and childcare grants",
                zh + " · 注册费减免、差旅和托育补助名额有限")
    return None


def _registered_grant_prices(c: Candidate) -> tuple[str, str] | None:
    if (c.funding_available is not True or c.funding_scope or c.source_conflicts or c.sessions
            or c.source_layer != "1" or not c.source_url or c.registry_id != c.source_url
            or not c.start_date or not c.end_date or not c.deadline or not c.deadline < c.start_date <= c.end_date
            or any(c.evidence_sources.get(k) != c.source_url for k in (
                "fee", "funding_evidence", "start_date", "end_date", "deadline", "funding_available", "funding_type",
            ))
            or c.evidence_sources.get("funding", c.source_url) != c.source_url
            or c.fee != c.fee_evidence or c.evidence_excerpts.get("fee", c.fee) != c.fee
            or c.evidence_excerpts.get("funding", c.funding_evidence) != c.funding_evidence):
        return None
    if (c.fee == "participation is free" and c.fee_eur == 0 and c.funding_type == ["travel grant"]
            and c.funding_evidence == (
                "travel & accommodation grants are available for a limited number of participants in need of "
                "financial assistance, with a preference given to students residing in low-income and "
                "lower-middle-income countries.")):
        return ("Limited need-based grants for travel and accommodation · Check eligibility",
                "差旅和住宿补助名额有限，按经济需要评选，申请前请核对条件")
    if (c.fee.startswith("STUDENTS/POSTDOCS EUR ") and set(c.funding_type) == {"travel grant", "fee waiver"}
            and ABSTRACT_AWARD.fullmatch(c.funding_evidence)):
        terms = financial_terms(c)
        if terms.support_status == "conditional" and (rates := academic_tariffs(terms, c.fee_evidence)):
            return (rates[0] + " · Travel grants and fee waivers depend on abstract quality",
                    rates[1] + " · 差旅补助与注册费减免按摘要质量评选")
    return None


def student_prices(candidate: Candidate, *, fee_only: bool = False) -> tuple[str, str] | None:
    """Keep the general tariff when a discount or exemption only applies to specific students."""
    if not fee_only and (summary := _course_summary(candidate)):
        return summary
    if prices := registered_prices(candidate, fee_only=fee_only):
        return prices
    if not fee_only and (prices := _registered_grant_prices(candidate)):
        return prices
    if waiver := _waiver_note(candidate):
        if fee_only:
            return waiver
        en, zh = waiver
        if candidate.funding_available is False and _OWN_COSTS.search(candidate.funding_evidence):
            return en + " · Lodging, meals and travel to the school at your expense", zh + " · 食宿及往返差旅自理"
        if candidate.funding_available is True and financial_terms(candidate).support_status == "conditional":
            awards = re.findall(r"\ba small number of bursaries between ([1-9]\d{0,5}) EUR "
                                r"and ([1-9]\d{0,5}) EUR\b", candidate.funding_evidence, re.I)
            if (len(awards) == 1 and int(awards[0][0]) <= int(awards[0][1])
                    and candidate.funding_scope in ("", candidate.funding_evidence)
                    and candidate.funding_type == ["bursary"]):
                span = "€" + "–".join(awards[0])
                return en + f" · Limited bursaries of {span}", zh + f" · 可申请 {span} 助学金，名额有限"
            return en + " · Support is conditional", zh + " · 资助有条件限制"
        return waiver
    if (candidate.fee == "No cost to students" and candidate.fee_eur == 0
            and candidate.funding_available is True and candidate.funding_scope in ("", STUDENT_BURSARY)
            and candidate.fee_evidence == candidate.funding_evidence == STUDENT_BURSARY):
        return ("No fee for students · Travel bursaries available but not guaranteed",
                "学生免项目费 · 可申请差旅补助，获资助情况以审核结果为准")
    if not candidate.fee or candidate.funding_available is True or not candidate.fee_eur:
        return None
    if affiliation := affiliate_prices(candidate):
        return affiliation
    rates = verified_student_rates(candidate.fee_evidence)
    if rates and rates[1] == candidate.fee and int(rates[1][:-1]) == candidate.fee_eur:
        return (f"Standard €{candidate.fee_eur:.0f} · Final-year bachelor’s, master’s and PhD students €{rates[3]} "
                "· PhD waiver subject to department and supervisor requirements",
                f"常规学费 €{candidate.fee_eur:.0f} · 本科毕业年级、硕士生和博士生 €{rates[3]} "
                "· 符合院系和导师条件的博士生免学费")
    return None


def limited_fee_discounts(candidate: Candidate) -> bool:
    """Separate a possible reduction from the ordinary registration price."""
    return bool(
        candidate.fee and candidate.fee_eur and candidate.fee_eur > 0 and not candidate.has_tiered_fee
        and candidate.funding_available is True and candidate.funding_scope in {"", candidate.funding_evidence}
        and re.fullmatch(r"(?:Financial support )?A (?:very )?limited number of scholarships, "
                         r"in the form of fee discounts, are available\.", candidate.funding_evidence.strip(), re.I)
        and financial_terms(candidate).support_status == "conditional"
    )


def board_and_travel_bursary(candidate: Candidate) -> tuple[str, str] | None:
    """Return the travel award's audience and sponsor only for an explicit fee-free package."""
    if (candidate.funding_available is not True or candidate.fee_eur != 0
            or candidate.fee.casefold() != "free of charge"
            or not FREE_PARTICIPATION.fullmatch(candidate.fee_evidence.strip())
            or (candidate.funding_scope and candidate.funding_scope != candidate.funding_evidence)):
        return None
    offer = MIXED_BOARD_OFFER.fullmatch(candidate.funding_evidence.strip())
    if not offer:
        return None
    terms = financial_terms(candidate)
    if (terms.accommodation, terms.meals, terms.travel_support) != ("covered", "covered", "conditional"):
        return None
    return offer["group"], offer["sponsor"] or ""


def cohort_support(candidate: Candidate) -> tuple[str, str] | None:
    """Describe the scope of a specific offer only when the reviewed facts still agree."""
    if (candidate.funding_available is not True or candidate.fee or candidate.fee_eur is not None
            or not candidate.funding_scope or candidate.funding_scope != candidate.funding_evidence):
        return None
    if ("fee waiver" in candidate.funding_type and candidate.fee_evidence == candidate.funding_scope
            and (waiver := PARTNER_WAIVER.fullmatch(candidate.funding_scope))):
        return "partner", waiver[1]
    base = candidate.funding_scope.removesuffix(" … " + COHORT_TRAVEL)
    if ("stipend" in candidate.funding_type and (award := COHORT_STIPEND.fullmatch(base))
            and candidate.duration_days and 0 <= int(award[2]) * 7 - candidate.duration_days <= 2):
        travel = base != candidate.funding_scope and "travel grant" in candidate.funding_type
        return "residential_travel" if travel else "residential", award[1]
    return None


def student_exemption(candidate: Candidate) -> tuple[str, str] | None:
    """An explicitly named student group pays nothing. Other rates remain unknown."""
    if (candidate.fee_eur is not None or candidate.funding_available is True
            or not candidate.fee or candidate.fee != candidate.fee_evidence):
        return None
    match = STUDENT_EXEMPTION.fullmatch(candidate.fee)
    return (match[1].casefold(), match[2]) if match else None


def stipend_and_travel_cap(candidate: Candidate) -> tuple[str, str]:
    """Keep a fixed stipend separate from travel reimbursement and fee amounts."""
    if (candidate.funding_available is not True or "stipend" not in candidate.funding_type
            or candidate.fee or candidate.fee_eur is not None or not recommendation_funding(candidate)):
        return "", ""
    evidence = candidate.funding_evidence
    amount = r"(\$[1-9]\d*(?:,\d{3})*)"
    award = _SUMMER_STIPEND.fullmatch(evidence)
    if award and "may not qualify for on-campus housing" in candidate.funding_scope:
        return award[1], ""
    if candidate.start_date and (dated := dated_stipend(evidence, candidate.start_date.year)) and dated[0] == evidence:
        return dated["amount"], ""
    offer = re.fullmatch(r"You receive a stipend of " + amount + r" \(distributed in \d+ payments\)\. "
                         r"These funds [^.]{1,180}\. Travel to/from [\w -]+ is covered up to " + amount
                         + r"\. We provide housing: [^.]{1,100} campus apartments\.", evidence, re.I)
    return (offer[1], offer[2]) if offer and not candidate.funding_scope else ("", "")


def participant_travel_costs(candidate: Candidate) -> bool:
    """Show explicit out-of-pocket costs even for fee-free programmes."""
    if candidate.fee_eur != 0 or candidate.funding_available is True:
        return False
    if FREE_WITH_OWN_COSTS.fullmatch(candidate.funding_evidence):
        return True
    return (candidate.funding_available is False and bool(re.search(
        r"\b(?:participants|students|applicants) are responsible for (?:covering )?their own "
        r"(?:travel and accommodation|accommodation and travel) costs\b", candidate.funding_evidence, re.I,
    )))


def includes_lunch_and_excursions(candidate: Candidate) -> bool:
    return bool(re.search(r"\bLunch(?:es)? and excursions are covered by the host\b", candidate.funding_evidence, re.I))


def free_course(candidate: Candidate) -> bool:
    """A fee statement alone cannot establish a mobility grant or free lodging."""
    return bool(candidate.fee_eur == 0 and candidate.funding_available is not True
                and not candidate.funding_evidence and not candidate.funding_scope
                and re.fullmatch(r"The (?:summer school|winter school|course) is free of charge\.",
                                 candidate.fee_evidence, re.I))


def registration_only_free(candidate: Candidate) -> bool:
    """Free registration with no stated support must not imply zero total cost."""
    if candidate.fee_eur != 0 or candidate.funding_available is True:
        return False
    if not re.search(r'free registration|registration (?:is )?free',
                     f'{candidate.fee} {candidate.fee_evidence}', re.I):
        return False
    terms = financial_terms(candidate)
    return all(value == 'unknown' for value in
               (terms.accommodation, terms.meals, terms.travel_support))


def financial_review_reasons(candidate: Candidate) -> list[str]:
    terms = financial_terms(candidate)
    reasons = []
    if terms.fee_status == 'provisional':
        reasons.append('participation fee is provisional')
    if candidate.funding_available is True and not candidate.funding_evidence.strip():
        reasons.append('funding claim has no supporting evidence')
    if candidate.funding_available is True and candidate.funding_evidence and terms.support_status == 'unknown':
        reasons.append('funding claim conflicts with benefit evidence or lacks an explicit offer')
    if 'conflicting' in {terms.support_status, terms.accommodation, terms.meals, terms.travel_support}:
        reasons.append('conflicting benefit coverage statements')
    if terms.support_status == 'conditional' and not candidate.funding_scope:
        reasons.append('conditional support needs coverage and eligibility review')
    return reasons
