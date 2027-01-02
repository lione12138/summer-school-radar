"""Translate explicit cost terms, without inferring prices or eligibility."""
from __future__ import annotations

import re


# Phrases have to end cleanly. A condition cut off mid-sentence can change
# who pays, when a refund is due or which part of the stay is covered.
_START = r"(?:^|(?<=[.!?;]) )"
_END = r"(?=\.(?: |$)|$)"
_PEOPLE = r"(?:students|participants|applicants)"
_STAY = r"(?:accommodation|housing|lodging)"
_TRIP_STAY = rf"(?:travel and {_STAY}|{_STAY} and travel)"
_TERMS = (
    (
        r"(?:there is no registration fee and )?limited funds are available for travel and local expenses",
        "Funds for travel and local expenses are limited. Plan to pay these costs until support is confirmed.",
        "差旅和当地开支补助有限，获批前请先按自付做预算。",
    ),
    (
        r"(?:the )?(?:fellowships?|scholarships?|grants?) (?:do|does) not cover travel expenses "
        r"(?:or|and) (?:assigned|course) readings",
        "The award excludes travel and assigned readings. Check library access before buying the readings.",
        "资助不含交通和指定读物。买书前可先查图书馆是否提供所需资料。",
    ),
    (
        r"(?:the )?(?:course |registration |participation )?fee does not include insurance\. "
        rf"{_PEOPLE} (?:should|must) arrange their own travel and health insurance",
        "Travel and health insurance are outside the fee. Arrange your own cover.",
        "费用不含旅行保险和医疗保险，需自行安排。",
    ),
    (
        r"(?:costs? of )?dorm accommodations? will be reimbursed by [\w-]+, contingent upon attendance\. "
        r"students (?:for the summer school )?are expected to cover the cost of travel",
        "Dorm reimbursement depends on attendance. Allow for the initial room payment and your own travel costs.",
        "宿舍费须实际出席后才能报销，需预留垫付住宿的钱和自理的交通费。",
    ),
    (
        rf"{_PEOPLE} are responsible for covering their own {_TRIP_STAY} costs, "
        r"with (?:our |a )?recommendation to apply for an Erasmus mobility grant from your university",
        "Travel and lodging are your responsibility. Ask your university about an Erasmus mobility grant before budgeting.",
        "交通与住宿需自行承担。可向本校咨询 Erasmus 流动资助，获批后再从预算中扣除。",
    ),
    (
        rf"(?:please note that )?{_PEOPLE} are responsible for their own: travel and transportation costs "
        r"accommodation other dinners and personal expenses visa application fees, where applicable",
        "Allow for travel, lodging, dinners outside the programme, personal expenses and any visa application fee.",
        "需另计交通、住宿、未包含的晚餐、个人开支及可能产生的签证申请费。",
    ),
    (
        r"(?:housing and transportation: )?students are responsible for arranging their own housing "
        r"and transportation to campus each day",
        "Arrange housing and daily transport to campus yourself. Check the commute before choosing a room.",
        "须自行安排住处和每天到校的交通，选房前先核对通勤路线。",
    ),
    (
        rf"(?:housing: )?{_STAY} is not provided(?:, but summer sublet apartments are widely available"
        r"(?: in [\w -]+)?(?: \([\w -]+\))?)?",
        "The programme does not provide housing. Check accommodation options and rates before committing.",
        "项目不提供住宿，请在确认参加前核对可选住处和租金。",
    ),
    (
        r"(?:please note that )?weekend (?:accommodation|housing) and meals are not included",
        "Set aside money for weekend accommodation and meals. Both are excluded from the price.",
        "报价不含周末住宿和餐食，请按行程另外预留周末的开支。",
    ),
    (
        rf"{_PEOPLE} are not provided with reimbursement for travel nor do they typically receive a meal plan",
        "Travel is not reimbursed. A meal plan is generally not provided.",
        "差旅费不报销，通常也不提供餐饮计划，请预留日常餐费。",
    ),
    (
        r"(?:your place in the (?:meeting|course|school) is only confirmed by paying the )?"
        r"registration fee,? (?:which )?is mandatory even (?:when receiving|with) a fee waiver",
        "You must pay the registration fee even if you receive a waiver. Check how and when it will be settled.",
        "即使获批注册费减免，也须先缴费。请提前确认后续结算方式和时间。",
    ),
    (
        rf"(?:however, )?{_PEOPLE} (?:will need to cover the costs of their|(?:must )?cover their own|"
        rf"are responsible for (?:covering )?their own) {_TRIP_STAY}(?: costs)?",
        "Budget for travel and accommodation separately unless you have confirmed funding.",
        "在资助落实前，请按自行承担交通和住宿费做预算。",
    ),
    (
        rf"{_PEOPLE} are responsible for (?:independently )?organi[sz]ing their (?:own )?{_TRIP_STAY}",
        "Arrange your own travel and accommodation. Check the total cost before booking.",
        "往返交通和住宿要自行安排，预订前请核算两项总费用。",
    ),
    (
        r"(?:no, )?travel to and from [\w -]+(?:, \w+)?[,]? is not covered by the program(?:me)? "
        r"and is the responsibility of the student",
        "Budget for your round trip to the host city. Students pay for this travel themselves.",
        "往返项目所在城市的交通费由学生承担，请单独留出这笔费用。",
    ),
    (
        rf"{_TRIP_STAY} are not included in the (?:registration |course |participation )?fees?"
        r"(?: — participants are expected to book and pay their own expenses)?",
        "Fees exclude travel and accommodation. Allow for both in your budget.",
        "费用不含交通与住宿，做预算时请单独考虑两项开支。",
    ),
    (
        rf"(?:{_STAY} is not included in the (?:participation|registration|course) fee|"
        rf"(?:please note that )?(?:the )?(?:course |registration |participation )?fee does not include {_STAY})",
        "The fee excludes accommodation. Check lodging costs separately.",
        "报名费不含住宿，做预算时须另查住宿费用。",
    ),
    (
        rf"(?:{_PEOPLE} are responsible for arranging their own {_STAY}|"
        rf"{_PEOPLE} (?:will be|are) responsible for their own accommodation arrangements)",
        "Arrange your own accommodation. Check rates and availability before booking.",
        "须自行安排住宿，预订前请确认房价和余位。",
    ),
    (
        r"(?:there will be no refund of paid tuition fees|(?:the )?tuition fees? (?:is|are) non-?refundable)",
        "Budget for non-refundable tuition if you withdraw. Confirm your availability before paying.",
        "主动退出时应按学费不退做预算，付款前请确认能按时参加。",
    ),
    (
        r"(?:the )?registration fee (?:is (?:[0-9]+ (?:[A-Z]{2,3}|Kč)|[€£$][0-9]+) and )?is non-?refundable",
        "The registration fee is non-refundable. Confirm your plans before paying.",
        "注册费缴纳后不退，付款前请确认行程。",
    ),
    (
        r"(?:[A-Z][A-Z0-9-]+|the (?:school|institute|program(?:me)?)) covers local expenses "
        r"(?:as well as|and) partial travel expenses for accepted students",
        "For funded students, local expenses are covered and travel is only partly covered. Budget for the difference.",
        "获资助的学生可获当地开支补助，差旅费只补助一部分，请为差额留出预算。",
    ),
    (
        r"(?:[A-Z]+ )?travel grants and registration fee waivers are allocated on the basis of "
        r"the quality of the submitted abstract",
        "Travel grants and fee waivers depend on abstract quality. Budget for travel and fees until the award is confirmed.",
        "差旅补助和注册费减免按摘要质量评选。结果确认前，请按全额差旅费和注册费准备预算。",
    ),
)
_NOTES = [(re.compile(_START + pattern + _END, re.I), en, zh) for pattern, en, zh in _TERMS]
_CLOSING = re.compile(
    _START + rf"{_PEOPLE} must cover their own {_STAY} and food costs for the last "
    r"([1-9](?:\.5)?) (days?|weeks?)(?: when back in [\w -]+(?:, \w+)?)?" + _END, re.I,
)
_LOCAL_TAX = re.compile(
    _START + r"it does not include: lunches, travel cost to reach the venue, accommodation and the local "
    r"tourist tax \(([1-9]\d?)€/person/each day\), the social dinner \(which is around ([1-9]\d{0,2})€\)" + _END, re.I,
)
_PARTNER = re.compile(
    _START + r"students and postdocs from domestic (?-i:([A-Z][A-Z0-9-]{1,21})) partner institutions "
    r"(?:can|may) receive travel support" + _END, re.I,
)
_CAP = r"([€£$](?:[1-9]\d{0,2},\d{3}|[1-9]\d{0,4}))"
_REIMBURSEMENT = re.compile(
    _START + r"(?:(?:the total stipend is [€£$][0-9,]+, and )?each (?:student|participant) "
    r"will be eligible to receive up to " + _CAP + r" in travel expense reimbursement|"
    r"each (?:student|participant) will receive reimbursement for up to " + _CAP +
    r" for travel expenses to and from the (?:summer )?program(?:me)?)" + _END, re.I,
)
_CONDITIONAL = re.compile(
    r"\b(?:unless|except(?:ion|ions)?|only if|instead|subject to|may vary|previously|formerly|last year|"
    r"some participants|in certain cases|depending on|for (?:domestic|international) (?:participants|applicants|students)|"
    r"previous (?:years?|editions?)|in contrast|this (?:only )?applies (?:only )?to|"
    r"(?:full|partial) refund|(?:fees?|tuition) (?:is|are) refundable|(?:will be|can be) refunded|"
    r"travel (?:is|will be) (?:fully )?(?:covered|free|included|reimbursed))\b",
    re.I,
)


def cost_note(text: str) -> tuple[str, str] | None:
    """Return one bilingual budgeting implication of an official excerpt."""
    if not isinstance(text, str) or not text or len(text) > 1600 or re.search(r"[<>]", text):
        return None
    line = re.sub(r" +([.,])", r"\1", " ".join(text.split()))
    if _CONDITIONAL.search(line):
        return None
    if m := _PARTNER.search(line):
        partner = m.group(1)
        return (
            f"Students and postdocs at domestic {partner} partner institutions may receive travel support. "
            "Check your institution's status.",
            f"主办国境内 {partner} 合作院校的学生和博士后可获差旅支持，请先核对院校资格。",
        )
    if m := _REIMBURSEMENT.search(line):
        if line.lower().count("up to") != 1 or re.search(r"\b(?:domestic|international|only|per trip)\b", line, re.I):
            return None
        amount = m.group(1) or m.group(2)
        return (
            f"Travel reimbursement is capped at {amount}. Check eligible expenses and budget for any excess.",
            f"差旅费报销上限为 {amount}，请核对可报销项目，并预留超出上限的费用。",
        )
    if re.search(rf"\b{_STAY} (?:is|will be) (?:fully )?(?:covered|free|included|reimbursed)\b", line, re.I):
        return None
    if m := _CLOSING.search(line):
        amount, unit = m.groups()
        zh = "天" if unit.lower().startswith("day") else "周"
        return (
            f"Budget separately for lodging and meals during the final {amount} {unit}.",
            f"项目最后 {amount} {zh}的住宿和餐食需自行承担，请为这段时间单独预留预算。",
        )
    if m := _LOCAL_TAX.search(line):
        tax, dinner = m.groups()
        return (
            f"Allow €{tax} per person per day for tourist tax and about €{dinner} for the social dinner. "
            "Lunches, travel and lodging are also excluded.",
            f"当地旅游税每人每天 €{tax}，集体晚餐约 €{dinner}。午餐、交通和住宿也未包含在内。",
        )
    for pattern, en, zh in _NOTES:
        if pattern.search(line):
            return en, zh
    return None
