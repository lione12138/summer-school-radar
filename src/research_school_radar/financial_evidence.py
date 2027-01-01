"""Small evidence facts for benefits; absence and negation are not offers."""
from dataclasses import dataclass
import re


@dataclass(frozen=True, slots=True)
class BenefitFact:
    benefit: str
    status: str
    evidence: str


ABSTRACT_AWARD = re.compile(
    r"Travel grants and registration fee waivers are available for participants\. "
    r"Selection of awardees is handled directly by the organizers\. ([A-Z]{2,12}) travel grants and "
    r"registration fee waivers are allocated on the basis of the quality of the submitted abstract\. "
    r"Applicants do not need to apply separately for these but should indicate on the registration form "
    r"if they wish to be considered\."
)


# A later participant obligation or a narrower set of payees defeats a
# guaranteed package, even when it is not part of the original offer sentence.
_EXPENSE = r"(?:wages?|salary|stipends?|financial support|funding|travel|housing|accommodation|meals?)"
PACKAGE_CONFLICT = re.compile(
    rf"\b(?:only (?:some |selected |eligible )?(?:students|participants|applicants) [^.?!]{{0,50}}{_EXPENSE}|"
    rf"(?:pay for|responsible for|cover|arrange) (?:their |your )?own {_EXPENSE}|"
    rf"{_EXPENSE} [^.?!]{{0,42}}(?:own expense|at (?:your|their) cost|limited to|only available|"
    r"restricted to|not (?:paid|included|provided|covered|guaranteed|available)|subject to funding)|"
    rf"(?:no|does not cover|without) {_EXPENSE})\b", re.I,
)


_BENEFITS = {
    'accommodation': r'\baccommodations?\b|\blodging\b',
    'meals': r'\bmeals\b|\bfull board\b',
    'travel': r'\btravel\b|\bairfare\b|国内旅費',
}
_PAYER = r'\b(?:applicants?|participants?|students?|attendees?|delegates?) '
_SCHOOL_GROUP = r'for the (?:summer|winter|spring|autumn|fall|training|doctoral) school '
# In "grants for participants cover travel" the grant is the payer.
_PAYMENT = (
    rf'(?:{_PAYER}are asked to make their own travel arrangements and cover their |'
    rf'(?:(?:^|(?<=[.!?;:] ))(?:each |all |every |other )?{_PAYER}'
    rf'|(?<!for ){_PAYER}(?:{_SCHOOL_GROUP})?(?:must|should|will|(?:will )?have to|need to|are required to|are expected to) )'
    r'(?:cover|pay for|fund) (?:(?:all|their|the|own|any) ){0,3}(?:costs? (?:of |for their ))?)'
)
_TRAVEL = r'(?:travel(?: costs?| expenses?)?|airfare|flights?)\b'
STUDENT_RATES = re.compile(
    r"\bTuition f ?ees: ([1-9]\d{1,4}€) (?:IMPORTANT NOTICE: )?"
    r"Bachelor[’']s \(last year\), Master[’']s and PhD students benefit from a special ([1-9]\d?)% discount\. "
    r"For them the tuition fees amount to ([1-9]\d{1,4})€\. "
    r"(PhD students enrolled in doctoral programs?) of the Department of [\w ()&-]{3,135} "
    r"and supervised by tutors of (?:of )?the Department of [\w &-]{3,110} "
    r"are exempt from the payment of the tuition fees\."
)


def verified_student_rates(quote: str) -> re.Match | None:
    """Require the published regular price, discount and reduced price to agree."""
    rates = STUDENT_RATES.fullmatch(quote)
    if rates and int(rates[1][:-1]) * (100 - int(rates[2])) == int(rates[3]) * 100:
        return rates
    return None


SELF_PAID_TRAVEL = re.compile(
    _PAYMENT + _TRAVEL +
    r"|\btravel to and from [\w '-]{2,35}, [A-Z]{2}, is not covered by the program(?:me)? "
    r"and is the responsibility of the (?:student|participant)\b", re.I,
)
FREE_PARTICIPATION = re.compile(
    r"\bParticipation in the (?:(?:summer|winter|spring|autumn) school|school|conference|course) is free of charge\s*\.",
    re.I,
)
# A restricted travel bursary does not change who normally pays the fare.
# Keep its audience and optional sponsor available to both language views.
_TRAVEL_BURSARY = re.compile(
    r"(?!(?:NO|NOT|NEVER|IF|ONLY|FORMERLY|PREVIOUSLY)\b)(?:(?P<sponsor>[A-Z]{2,12}) )?"
    r"[Tt]ravel bursaries are available to students from (?P<group>low-GDP|low-income) countries\."
)
CAPPED_TRAVEL = re.compile(
    r"(?:[1-9]\d?|one|two|three|four|five|six|seven|eight|nine|ten) travel (?:stipends|grants) "
    r"of up to € ?[1-9]\d{0,2}(?:,\d{3})? are available for participants from "
    r"[\w' -]{3,75} countries(?:, [\w' -]{3,100})?\.", re.I,
)
PARTICIPANT_PRICE = re.compile(
    r"(?:The )?(?:participation|registration|course) fee is (?P<price>€ ?[1-9]\d{0,4}) ?[,.](?= |$)(?! \d)", re.I,
)
RESIDENTIAL_PRICE = re.compile(
    r"\bThe (?:course )?fee is (?P<price>[£€$][1-9]\d{0,3}(?:,\d{3})?) \(including accommodation\)\."
)
PARTICIPANT_FARE = re.compile(
    r"\bTravel to and from (?P<city>[A-Z][\w'-]*(?: [A-Z][\w'-]*){0,3})(?: and health insurance)? "
    r"(?:is|are) the (?:sole )?responsibility of the (?:course )?participants?\."
)
MIXED_BOARD_OFFER = re.compile(
    r"\bAccommodation and meals will be provided, but (?:delegates|participants|students) "
    r"(?:will have to|must) cover (?:the cost for their|their own) travel"
    r"(?: to [A-Z][\w’'-]*(?: [A-Z][\w’'-]*){0,3})?\. "
    + _TRAVEL_BURSARY.pattern
)
FREE_WITH_OWN_COSTS = re.compile(
    r"\bThere is no participation fee for the [\w ]{2,14}school; "
    r"applicants cover their own accommodation and travel\b\.?", re.I,
)
# A price can cover a service without the host paying for it. Match the
# payer and predicate only, so an independent grant remains eligible.
FEE_INCLUSION = re.compile(
    r"\b(?:fees?|price|tuition)(?: of (?:[A-Z]{3} )?[€$£]?\s*\d[\d,.]*)? "
    r"(?:(?:also|will|fully) ){0,2}covers?\b|"
    r"\bcovered (?:by|in) (?:(?:the|this|your|course|registration|tuition|participation) ){0,3}(?:fees?|price)\b",
    re.I,
)
# Stop before a new predicate, e.g. "and accommodation is covered by the host".
_COST = rf'(?:{_TRAVEL}|accommodations?\b|lodging\b|meals\b)(?! (?:is|are|will be)\b)'
_SELF_PAID_COSTS = re.compile(
    _PAYMENT + rf'(?P<costs>{_COST}(?: (?:and|or) {_COST}){{0,2}})', re.I,
)
_NEGATIVE = re.compile(
    r'\b(?:not|never)\s+(?:be\s+)?(?:covered|provided|reimbursed|included|available)|'
    r'\bno\s+(?:travel\s+)?(?:support|funding)|'
    r'\b(?:paid|covered)\s+(?:for\s+)?by\s+(?:the\s+)?participants|'
    r'\b(?:at (?:an? )?(?:extra|additional) cost|for (?:an? )?(?:extra )?fee)\b', re.I,
)
_POSITIVE = re.compile(
    r'\bwill be provided (?:hotel )?accommodation\b|'
    r'\bcover(?:ed|s)?\b|\bscholarships?,? covering\b|\breimburs\w+|\b(?:support|assistance|grants?)\b|補助|'
    r'\b(?:travel|airfare) funding is subject to\b|\ballowance for (?:domestic )?travel\b|'
    r'\b(?:meals?|food|accommodation) (?:are|is|will be) provided\b|'
    r'\baccommodation (?:at [\w -]{2,50} will be provided|provided free[ -]of[ -](?:charge|cost))\b', re.I,
)
# Apply explicit limits both to a benefit clause and to the whole award when
# the restrictions and the list of covered costs are in separate sentences.
AWARD_RESTRICTION = re.compile(
    r'\ballocated on the basis of the quality of the submitted abstract\b|'
    r'\b(?:a )?(?:very )?small number of (?:travel )?(?:scholarships|grants|waivers|bursaries|awards)\b|'
    r'\b(?:restricted (?:exclusively )?to|reserved for|only (?:to|for|if)|eligibility restrictions apply|'
    r'with (?:particular|special) attention to underrepresented groups|'
    r'(?:some|selected|a subset of) (?:of the )?(?:participants|students|applicants|attendees)|'
    r'(?:participants|students|applicants|researchers|attendees) (?:from|based in|residing in|enrolled at|affiliated with)|'
    r'(?:member|partner|affiliated) (?:universities|institutions)|for early-career participants|'
    # A $6,300 stipend is an amount, not a limit of 300 awards.
    r'(?<!\d[,.])(?<![$€£¥])(?<![$€£¥] )(?<!USD )(?<!EUR )(?<!GBP )'
    r'(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|several|a few) '
    r'(?:(?:full|partial|fully funded|partially funded|registration|tuition|fee|travel) ){0,3}'
    r'(?:scholarships?|grants?|waivers?|bursar(?:y|ies)|fellowships?|stipends?|awards?))\b', re.I,
)
_CONDITIONAL = re.compile(
    r'\b(?:may|might|possible|limited|selected|eligible|competitive|if|subject to|depending on|'
    r'apply for|conditional|not guaranteed)\b|可能', re.I,
)

# Only the explicit list of benefits promised to admitted participants.
# "Housing" in a campus guide and the travel destination alone prove nothing.
SCHOOL_HOUSING = re.compile(
    r"\bFor (?:successful|accepted|admitted) (?:applicants|students|participants): (?:> )?"
    r"The (?P<school>(?:Summer|Winter|Spring|Autumn|Training) School) will cover the following costs: "
    r"(?:- The (?:scientific|academic) program(?:me)? )?- (?P<stay>(?:Housing|Accommodation|Lodging) "
    r"from (?P<arrival>\w+day \w+ \d{1,2}) to (?P<departure>\w+day \w+ \d{1,2}) "
    r"\((?P<nights>[1-9]\d?) nights?\))", re.I,
)
CAMPUS_AWARD = re.compile(
    r"\b(?:[Ss]uccessful applicants|[Aa]dmitted students|[Aa]ll participants) will receive paid round[- ]trip travel to "
    r"(?P<city>[A-Z][\w'-]*(?: [A-Z][\w'-]*){0,3}, [A-Z]{2}), (?:and )?on[- ]campus housing for the duration "
    r"of the (?:school|course|program(?:me)?)(?P<stipend>, and a stipend totall?ing "
    r"\$[1-9]\d*(?:,\d{3})*(?: for the \w+ weeks)?)?\.(?!\d)"
)


RESIDENTIAL_AWARD = re.compile(
    r"Participants will be provided with financial support to meet costs of "
    r"room, board and round[- ]trip travel, plus a stipend \(\$[1-9][\d,]*/week\)\."
)

RESEARCH_STAY_AWARD = re.compile(
    r"The host research group covers the costs of housing for the whole period of the research stay "
    r"and reimburses travel costs to (?P<country>[A-Z][\w-]*(?: [A-Z][\w-]*){0,3}) for the selected applicant\."
)
SCHOLAR_HOUSING = re.compile(r"All [\w-]+ Scholars will be housed in a (?P<city>[A-Z][\w-]+) college, free of charge\.")
SCHOLAR_TRAVEL = re.compile(
    r"Scholars not normally resident in (?P<city>[A-Z][\w-]+) will be able to claim up to (?P<cap>£[1-9]\d*(?:,\d{3})*) "
    r"towards the cost of travel from their home to (?P=city)\. "
    r"Receipts and reimbursement claim forms will need to be provided\."
)

RESIDENTIAL_STIPEND = re.compile(
    r"\bThe total stipend is \$[1-9][\d,]*, and each student will be eligible to receive up to "
    r"\$[1-9][\d,]* in travel expense reimbursement\. Housing is included with the program, "
    r"and room choices are based on availability at the ([A-Z]{2,8}) dorms \(i\.e\. single or shared rooms\)\."
)
_HOUSING_PROMISE = re.compile(
    r"(?:Additionally, )?(?:students|participants|interns) (?:will )?receive free housing|"
    r"(?:Stipends, Lodging, and Travel Expenses: )?(?:students|participants|interns) will receive "
    r"a \$[1-9][\d,]* stipend and university housing is provided\.|"
    r"Housing and travel expenses will be covered\.", re.I,
)
_AIRFARE_PROMISE = re.compile(
    r"(?:Travel Expenses : )?The program(?:me)? will provide round-trip airfare for [^.]{1,240}\.", re.I,
)


STIPEND_HOUSING = re.compile(
    r"Participants will receive: A \$[1-9]\d*(?:,\d{3})* stipend\. "
    r"Housing (?:\+|and) \$[\d,]+ meal card at (?:The |the )?"
    r"((?:University of |College of )[A-Z][\w'-]+(?: (?:at|[A-Z][\w'-]+)){0,6})\."
)


_ATTENDANCE_GRANT = re.compile(
    r"(?:^|(?<=[.!?] ))(?:Grants?: )?"
    r"(A limited number of grants are available to support the attendance of selected participants"
    r"(?:, with priority given to participants from developing countries)?\.)", re.I,
)
_GRANT_CONFLICT = re.compile(
    r"\b(?:grants?|funds|funding|financial|assistance|visas?|scholarships?|bursaries|"
    r"closed|expired|withdrawn|exhausted|unavailable|cancelled|canceled|"
    r"not|never|cannot|no (?!registration fee\b)|without|suspended|discontinued|"
    r"previous(?:ly)?|former(?:ly)?|past|archive[ds]?|last year|last edition|"
    r"other applicants|self[- ]funded|"
    r"(?:deadlines?|apply|applications?|requests?)\b[^.;]{0,80}\bsupport|"
    r"support\b[^.;]{0,80}\b(?:deadlines?|by|before|due|until|requests?|applications?))\b", re.I,
)


STUDENT_EXEMPTION = re.compile(
    r"\b(Participation|Registration) is free(?: of charge)? for ([\w '’-]{2,60}) students\.", re.I,
)
COHORT_TRAVEL = "Funds are available to cover travel costs at the start and end of the program."
COHORT_STIPEND = re.compile(
    r"\bStudents will receive a total (\$[1-9]\d*(?:,\d{3})*) stipend for the (\d{1,2})-week program duration\. "
    r"Students will be housed on campus at no cost and provided with a weekly stipend for food\."
)
PARTNER_WAIVER = re.compile(
    r"\bTuition and registration fees are waived for students from "
    r"([\w -]{2,50}) partner institutions and institutions by invitation\."
)


def dated_stipend(text: str, edition_year: int) -> re.Match[str] | None:
    """A unique participant award must name the same year as the scheduled cohort."""
    offers = list(re.finditer(
        r"\bApplicants selected to participate in (?P<code>[A-Z][A-Z0-9]{1,15}) receive a stipend"
        r"(?: and are provided housing on an as-needed basis)?\. "
        r"The stipend for (?P<year>20\d{2}) is (?P<amount>\$[1-9]\d*(?:,\d{3})*)(?:\.00)?"
        r"(?:, and is provided to participants in two equal payments)?\.(?!\d)", text,
    ))
    return offers[0] if len(offers) == 1 and int(offers[0]["year"]) == edition_year else None


def attendance_grant(text: str, edition_year: int) -> str:
    """Bind one explicit attendance offer to one call, never to a separate aid window."""
    match = _ATTENDANCE_GRANT.search(text)
    if not match:
        return ""
    # The general deadline may be the only *parsed* date, even when an
    # earlier cutoff for financial or visa support appears elsewhere.
    rest = text[:match.start()] + text[match.end():]
    if _GRANT_CONFLICT.search(rest) or any(int(year) != edition_year for year in re.findall(r"\b20\d\d\b", rest)):
        return ""
    return match[1]


def benefit_facts(text: str) -> tuple[BenefitFact, ...]:
    facts = []
    if SCHOOL_HOUSING.fullmatch(text.strip()):
        return (BenefitFact("accommodation", "covered", text.strip()),)
    if re.search(r"\b(?:accepted|admitted) (?:students|participants) (?:will )?receive "
                 r"[^.;]{1,60}, free housing, and reimbursement for round-trip travel expenses\.", text, re.I):
        facts.append(BenefitFact('accommodation', 'covered', text.strip()))
    if re.match(r"Participants are given a university residence hall room(?: \(single occupancy\))? "
                r"and a (?:modest )?living allowance of [$£€]\d", text):
        facts.append(BenefitFact('accommodation', 'covered', text.strip()))
    if re.search(r"\bAccepted students are responsible for housing, room and board costs\.", text, re.I):
        facts.append(BenefitFact('accommodation', 'not_covered', text.strip()))
    # A cash award is a distinct benefit even when the participant uses
    # it to pay for their own lodging. Never infer that lodging is free.
    cash = re.match(r"(?:Accepted|Admitted) (?:students|participants) (?:will )?receive "
                    r"(?:approximately )?[$£€][1-9][\d,]* per week for \w+ weeks in financial support\.", text)
    if cash:
        facts.append(BenefitFact('stipend', 'covered', cash[0]))
    # A capped meal card does not promise full board.
    if STIPEND_HOUSING.fullmatch(text.strip()):
        facts.append(BenefitFact('accommodation', 'covered', text.strip()))
    # "Accommodation (incl. breakfast) ... will be covered" is one promise.
    for sentence in re.split(r'(?<!\bincl\.)(?<=[.!?。])\s+|;\s*|\s+(?:but|while|whereas)\s+'
                             r'|,\s*(?=travel\b|meals\b|accommodation\b)', text, flags=re.I):
        # A flattened list of arrangements can run into a new award section.
        # Help finding accommodation is not a promise to pay for it.
        if re.search(r"\bmake their own arrangements for:", sentence, re.I):
            heading = re.search(r"\b(?:Bursaries|Scholarships|Grants) (?:The|A|We)\b", sentence)
            if not heading:
                continue
            sentence = sentence[heading.end():]
        payment = _SELF_PAID_COSTS.search(sentence)
        included = FEE_INCLUSION.search(sentence)
        if (re.fullmatch(r"The program(?:me)? covers housing costs\.", sentence, re.I)
                or re.fullmatch(r"\w+ provides a [A-Z]{3,10} scholarship and accommodation to participants\.", sentence)):
            facts.append(BenefitFact("accommodation", "covered", sentence))
            continue
        package = CAMPUS_AWARD.search(sentence)
        if package and re.search(r"\b(?:not|never|no|formerly|last year)\b", sentence[:package.start()], re.I):
            package = None
        residential = RESIDENTIAL_AWARD.fullmatch(sentence.strip())
        airfare = _AIRFARE_PROMISE.fullmatch(sentence)
        housing = _HOUSING_PROMISE.fullmatch(sentence) or SCHOLAR_HOUSING.fullmatch(sentence)
        # In this promise selection means admission to the research stay.
        # A separate restriction on the whole award still applies at normalization.
        if RESEARCH_STAY_AWARD.fullmatch(sentence):
            facts.extend(BenefitFact(benefit, "covered", sentence) for benefit in ("accommodation", "travel"))
            continue
        for benefit, pattern in _BENEFITS.items():
            promised = (residential or (package and benefit in {"travel", "accommodation"})
                        or (airfare and benefit == "travel") or (housing and benefit == "accommodation"))
            if not promised and not re.search(pattern, sentence, re.I):
                continue
            if included or re.search(r'not stated|not specified', sentence, re.I):
                status = 'unknown'
            elif _NEGATIVE.search(sentence) or (payment and re.search(pattern, payment['costs'], re.I)):
                status = 'not_covered'
            elif benefit == 'travel' and (_TRAVEL_BURSARY.fullmatch(sentence.strip())
                                           or CAPPED_TRAVEL.fullmatch(sentence.strip())):
                status = 'conditional'
            elif promised or _POSITIVE.search(sentence) or re.search(
                    r"\bUniversity will pay for lodging, instruction, and course materials\.", sentence):
                status = 'conditional' if _CONDITIONAL.search(sentence) or AWARD_RESTRICTION.search(sentence) else 'covered'
            else:
                continue
            facts.append(BenefitFact(benefit, status, sentence.strip()))
    return tuple(facts)


def benefit_status(facts: tuple[BenefitFact, ...], benefit: str) -> str:
    statuses = {fact.status for fact in facts if fact.benefit == benefit}
    # Self-payment followed by an application for assistance is conditional,
    # never a promise that every participant's travel is reimbursed.
    if 'conditional' in statuses:
        return 'conditional'
    if {'covered', 'not_covered'} <= statuses:
        return 'conflicting'
    for status in ('not_covered', 'covered'):
        if status in statuses:
            return status
    return 'unknown'
