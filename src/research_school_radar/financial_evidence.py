"""Small evidence facts for benefits; absence and negation are not offers."""
from dataclasses import dataclass
import re


@dataclass(frozen=True, slots=True)
class BenefitFact:
    benefit: str
    status: str
    evidence: str


_BENEFITS = {
    'accommodation': r'\baccommodations?\b|\blodging\b',
    'meals': r'\bmeals\b|\bfull board\b',
    'travel': r'\btravel\b|\bairfare\b|国内旅費',
}
_PAYER = r'\b(?:applicants?|participants?|students?|attendees?) '
# In "grants for participants cover travel" the grant is the payer.
_PAYMENT = (
    rf'(?:(?:^|(?<=[.!?;:] ))(?:each |all |every |other )?{_PAYER}'
    rf'|{_PAYER}(?:must|should|will|have to|need to|are required to|are expected to) )'
    r'(?:cover|pay for|fund) (?:(?:all|their|the|own|any) ){0,3}'
)
_TRAVEL = r'(?:travel(?: costs?| expenses?)?|airfare|flights?)\b'
SELF_PAID_TRAVEL = re.compile(_PAYMENT + _TRAVEL, re.I)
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
    r'\bcover(?:ed|s)?\b|\breimburs\w+|\b(?:support|assistance|grants?)\b|補助|'
    r'\b(?:travel|airfare) funding is subject to\b|\ballowance for (?:domestic )?travel\b|'
    r'\b(?:meals?|food|accommodation) (?:are|is|will be) provided\b|'
    r'\baccommodation (?:at [\w -]{2,50} will be provided|provided free[ -]of[ -](?:charge|cost))\b', re.I,
)
# Apply explicit limits both to a benefit clause and to the whole award when
# the restrictions and the list of covered costs are in separate sentences.
AWARD_RESTRICTION = re.compile(
    r'\b(?:restricted to|reserved for|only (?:to|for|if)|eligibility restrictions apply|'
    r'(?:some|selected|a subset of) (?:of the )?(?:participants|students|applicants|attendees)|'
    r'(?:participants|students|applicants|researchers|attendees) (?:from|based in|residing in|enrolled at|affiliated with)|'
    r'(?:member|partner|affiliated) (?:universities|institutions)|'
    r'(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|several|a few) '
    r'(?:(?:full|partial|registration|tuition|fee|travel) ){0,3}'
    r'(?:scholarships?|grants?|waivers?|bursar(?:y|ies)|fellowships?|stipends?|awards?))\b', re.I,
)
_CONDITIONAL = re.compile(
    r'\b(?:may|might|possible|limited|selected|eligible|competitive|if|subject to|depending on|'
    r'apply for|conditional|not guaranteed)\b|可能', re.I,
)


def benefit_facts(text: str) -> tuple[BenefitFact, ...]:
    facts = []
    for sentence in re.split(r'(?<=[.!?。])\s+|;\s*|\s+(?:but|while|whereas)\s+|,\s*(?=travel\b|meals\b|accommodation\b)', text, flags=re.I):
        payment = _SELF_PAID_COSTS.search(sentence)
        for benefit, pattern in _BENEFITS.items():
            if not re.search(pattern, sentence, re.I):
                continue
            if re.search(r'not stated|not specified', sentence, re.I):
                status = 'unknown'
            elif _NEGATIVE.search(sentence) or (payment and re.search(pattern, payment['costs'], re.I)):
                status = 'not_covered'
            elif _POSITIVE.search(sentence):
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
