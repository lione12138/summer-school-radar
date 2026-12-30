"""Travel conditions for the application checklist. Never infer a fare from a stipend."""
from __future__ import annotations

import re

from .application_support import NEED_BASED_TRAVEL, ExpenseNote
from .models import Candidate


_AMOUNT = r"[$£€][1-9]\d{0,4}(?:,\d{3})?"
_PLACE = r"[A-Z][A-Za-zÀ-ÿ'’-]{1,25}(?: [A-Z][A-Za-zÀ-ÿ'’-]{1,25}){0,3}"


def _awards(text: str, separate_aid: bool) -> tuple[str, str] | None:
    if m := re.fullmatch(
        rf"They will be sponsored by [A-Z]{{2,12}} to cover accommodation and meals, as well as up to "
        rf"({_AMOUNT}) for travelling to ({_PLACE})\.", text,
    ):
        return f"Up to {m[1]} for travel to {m[2]}", f"前往 {m[2]} 的差旅补助最高 {m[1]}"
    if text.endswith(".") and NEED_BASED_TRAVEL.fullmatch(text[:-1]):
        return ("Need-based travel scholarship · Can be requested alongside registration aid",
                "有经济需要者可申请差旅奖学金，可与注册费补助同时申请")
    # A threshold for exceptional review is neither a cap nor a promised amount.
    if m := re.fullmatch(
        r"Only participants from developing countries \(as defined by the IMU classification ?\) are eligible for funding\. "
        r"When you apply, you will be asked for an estimate of the cost of your trip\. "
        rf"Requests in excess of ({_AMOUNT}) will only be considered in exceptional circumstances\. "
        r"In all cases, partial funding may be granted\.", text,
    ):
        en = f"Submit a travel estimate · Partial aid possible · Requests over {m[1]} considered only in exceptional cases"
        zh = f"申请时需估算旅费 · 可能仅获部分资助 · 超过 {m[1]} 仅在特殊情况下考虑"
        if separate_aid:
            return en, zh
        return f"IMU developing countries only · {en}", f"仅限来自 IMU 所列发展中国家的参与者 · {zh}"
    if re.fullmatch(
        r"Travel grants and registration fee waivers are available for participants\. "
        r"Selection of awardees is handled directly by the organizers\. "
        r"(?:[A-Z]{2,12} )?travel grants and registration fee waivers are allocated on the basis of the quality "
        r"of the submitted abstract\. Applicants do not need to apply separately for these but should indicate "
        r"on the registration form if they wish to be considered\.", text,
    ):
        return ("Travel grants awarded on abstract quality · Indicate interest on the registration form",
                "差旅补助按摘要质量评选 · 请在注册表中注明申请意向")
    if re.fullmatch(r"(?:There is no registration fee and )?[Ll]imited funds are available for travel and local expenses\.",
                    text):
        return "Limited funds for travel and local expenses", "差旅及当地开支的资助有限，不保证获得"
    if re.fullmatch(
        r"Financial support for travel and accommodation may be considered for applicants without external funding "
        r"or salary\. Applicants who wish to request financial support must do so at the time of application submission\.",
        text,
    ):
        return ("Applicants without external funding or salary may request support when applying",
                "无外部资助或薪酬者可申请差旅支持，须随项目申请一并提出")
    if re.fullmatch(
        r"Participants, however, will be responsible for covering their travel expenses "
        r"\(in cases of hardship these can be covered by a limited number of scholarships\)\.", text,
    ):
        return "Self-paid · Limited hardship scholarships may cover travel", "差旅自理 · 经济困难者可争取有限的奖学金支持"
    if m := re.fullmatch(
        r"We offer up to ([1-9]\d{0,2}) fully funded scholarships, covering accommodation and travel expenses\.", text,
    ):
        return (f"Up to {m[1]} scholarships include travel and accommodation",
                f"最多 {m[1]} 个奖学金名额，获奖者可获差旅及住宿支持")
    return None


def _reimbursements(text: str) -> tuple[str, str] | None:
    if m := re.fullmatch(
        rf"(?:Participants are given a university residence hall room \(single occupancy\) and a modest living "
        rf"allowance of {_AMOUNT} for the [\w-]+ program \(paid in two disbursements\)\. )?"
        rf"Travel reimbursements up to ({_AMOUNT}) for flights and ({_AMOUNT}) for those driving personal "
        rf"vehicles to ({_PLACE}) are provided\.", text,
    ):
        return (f"Reimbursement up to {m[1]} for flights or {m[2]} for driving a personal vehicle to {m[3]}",
                f"乘机报销上限 {m[1]} · 驾驶私家车前往 {m[3]} 的报销上限 {m[2]}")
    if m := re.fullmatch(
        rf"(?:Participants in the \d{{1,2}}-week program are provided {_AMOUNT} stipends, housing in nearby "
        rf"apartments, and {_AMOUNT} for food\. In addition, they receive |Participants receive )"
        rf"up to ({_AMOUNT}) for documented travel expenses \(direct route from either home or school to begin "
        r"the program, and by direct route to home or school at the end of the program\)\.", text,
    ):
        return (f"Up to {m[1]} with documentation · Direct routes to and from home or school at the start and end",
                f"凭证明最高报销 {m[1]} · 限项目开始和结束时往返住所或学校的直接路线")
    if m := re.fullmatch(
        rf"Selected participants receive: A summer research stipend of {_AMOUNT}\. On-campus housing for the "
        rf"duration of the program\. Meal support\. Travel assistance of up to ({_AMOUNT})\.", text,
    ):
        return f"Selected participants · Up to {m[1]} for travel", f"入选者差旅支持最高 {m[1]}"
    if re.fullmatch(
        r"(?:Travel Support )?Fellows who travel to participate in the [\w ]{2,60} will receive: "
        r"Reimbursement for approved round-trip travel expenses for traveling to and from the program\.", text,
    ):
        return "Approved round-trip expenses reimbursed", "报销经批准的往返差旅费"
    return None


def _transport(text: str) -> tuple[str, str] | None:
    if m := re.fullmatch(
        rf"Compensation of {_AMOUNT} Free housing provided for those outside of the metro ({_PLACE}) area "
        r"Free one-time roundtrip airfare to/from \1 airport to allow students who are located more than "
        r"four hours from \1 \(and coming from a location in the United States or its territories\) "
        r"to relocate for the summer to attend the program", text,
    ):
        return (f"One round-trip airfare to {m[1]} airport for students over four hours away "
                "travelling from the US or its territories",
                f"从美国或其属地出发、距 {m[1]} 超过 4 小时路程的学生可获一次往返当地机场的机票")
    if m := re.fullmatch(
        rf"(?:Compensation )?Students will receive a {_AMOUNT} stipend and an? ([A-Z]{{2,12}}) card for "
        rf"({_PLACE})-area public transportation to use during the (?:internship|program) period\.", text,
    ):
        return ExpenseNote(f"{m[1]} card for local transit in {m[2]} during the programme",
                           f"项目期间提供 {m[2]} 地区公交卡（{m[1]}）")
    if m := re.fullmatch(rf"[Aa]ccommodation, meals, and transportation from ({_PLACE}) are provided at no additional cost\.",
                         text):
        return f"Transport from {m[1]} at no extra cost", f"从 {m[1]} 出发的交通无需另付费"
    if m := re.fullmatch(
        rf"Every selected fellow receives comprehensive financial support - there is no cost to participate\. "
        rf"This includes a monthly stipend of approximately {_AMOUNT} net, fully funded student accommodation in "
        rf"({_PLACE}), a \1 public transport card, and reimbursement of travel costs to and from \1\."
        r"(?: Visa costs are also covered\. There is no application fee\. Medical insurance is covered as part of "
        r"your employment\.)?", text,
    ):
        return (f"Selected fellows · Round-trip reimbursement and a {m[1]} public transport card",
                f"入选者可报销往返 {m[1]} 的差旅费，并获当地公交卡")
    if m := re.fullmatch(
        rf"([\w -]{{2,45}} Scholars)[’'] benefits include a stipend, round-trip air travel to ({_PLACE}), "
        r"paid summer session tuition, housing, and meal allowance on campus\.", text,
    ):
        return f"{m[1]} · Round-trip flights to {m[2]}", f"{m[1]} 可获往返 {m[2]} 的机票"
    if m := re.fullmatch(
        rf"Our [A-Z]{{2,12}} program includes a stipend and food allowance of {_AMOUNT}, as well as reasonable "
        rf"travel expenses to/from ({_PLACE})\.", text,
    ):
        return f"Reasonable travel expenses to and from {m[1]}", f"支持往返 {m[1]} 的合理差旅开支"
    if re.fullmatch(rf"receive stipends of {_AMOUNT} and an allowance for travel expenses within the United States\.", text):
        return "US domestic travel allowance", "提供美国境内差旅补贴"
    if re.fullmatch(
        rf"(?:[A-Z]{{2,12}} participants receive a stipend of {_AMOUNT}, plus a travel allowance|"
        rf"Participants will receive a stipend of {_AMOUNT}, travel allowances, and apartment-style housing on "
        rf"the {_PLACE} campus)\.", text,
    ):
        return "Travel allowance provided", "提供差旅补贴"
    return None


def travel_note(candidate: Candidate, quote: str, *, separate_aid: bool = False) -> tuple[str, str] | None:
    """The caller verifies the citation URL. A summary can veto a claim, never establish it."""
    text = " ".join(quote.split())
    if not text or text != " ".join(candidate.funding_evidence.split()):
        return None
    scope = " ".join(candidate.funding_scope.split())
    if scope and scope not in text:
        domestic = (text.endswith("an allowance for travel expenses within the United States.")
                    and re.fullmatch(r"Each [A-Z]{2,10} Fellow receives a USD [\d,]+ stipend and an allowance "
                                     r"for US domestic travel\.", scope))
        if not domestic and not re.fullmatch(
            r"The costs of some optional planned recreational activities \(e\.g\., [\w ]+\) are borne by the student\.",
            scope,
        ):
            return None
    if candidate.funding_available is False and re.fullmatch(
        r"participants are responsible for their own: Travel and transportation costs Accommodation "
        r"Other dinners and personal expenses Visa application fees, where applicable\. "
        r"No scholarships are available to cover these additional costs\.(?: The training team will provide \w+)?",
        text,
    ):
        return "Travel and transport at your own expense", "差旅及交通费自理"
    if candidate.funding_available is not True:
        return None
    return _awards(text, separate_aid) or _reimbursements(text) or _transport(text)
