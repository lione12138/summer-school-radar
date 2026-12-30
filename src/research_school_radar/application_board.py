"""Edition-specific room and meal notes from the cited funding quotation only."""
from __future__ import annotations

import re

from . import stipend_terms as awards
from .application_support import ExpenseNote, current_award
from .financial_normalization import financial_terms, stipend_and_travel_cap
from .models import Candidate


_Notes = dict[str, tuple[str, str]]
_MONEY = r"\$[1-9]\d{0,3}(?:,\d{3})?"
_CAMPUS = ("Campus housing provided", "提供校内住宿")
_FREE = ("Free accommodation provided", "提供免费住宿")
_FREE_CAMPUS = ("Free campus housing", "免费校内住宿")
_DORM = ("Dormitory room provided", "提供宿舍")


def _stipend_board(candidate: Candidate, quote: str) -> _Notes:
    # Reuse the same checks for weeks, arithmetic, scope and campus as the award summary.
    award = awards.stipend_terms(candidate)
    if not award:
        return {}
    if m := awards.WEEKLY.fullmatch(quote):
        return {"accommodation": _DORM,
                "meals": (f"Food allowance {m[2]} a week · {m[6]} total", f"每周餐补 {m[2]}，共 {m[6]}")}
    if m := awards.REU_APARTMENTS.fullmatch(quote):
        return {"accommodation": ("Nearby apartment provided", "提供附近公寓"),
                "meals": (f"Food allowance {m[2]}", f"餐补 {m[2]}")}
    if m := awards.REU_BOARD_ALLOWANCE.fullmatch(quote):
        return {"accommodation": _CAMPUS, "meals": (f"Meal allowance {m['meals']}", f"餐补 {m['meals']}")}
    if awards.INTERNSHIP_ALLOWANCE.fullmatch(quote):
        return {"accommodation": _FREE_CAMPUS, "meals": ("Daily food allowance", "提供每日餐补")}
    if awards.CAMPUS_SUPPORT.fullmatch(quote):
        return {"accommodation": _FREE_CAMPUS,
                "meals": ("Campus meals and a food allowance", "提供校内餐食及餐补")}
    if awards.RESIDENT_PAY.fullmatch(quote):
        return {"accommodation": _FREE}
    if awards.REU_CAMPUS.fullmatch(quote) or awards.LAB_HOUSING.fullmatch(quote):
        return {"accommodation": _CAMPUS}
    if awards.COSTS.fullmatch(quote.partition(" … ")[0]):
        return {"accommodation": ("Housing costs covered", "承担住宿费"), "meals": ("Meals covered", "承担餐费")}
    if award.variable_composition and (m := awards.HOUSING.fullmatch(quote.partition(" … ")[2])):
        return {"accommodation": (f"About {m[1]} total · Reimbursement depends on the grant",
                                  f"住宿总费约 {m[1]}，能否报销及额度取决于资助来源")}
    return {}


def _package(quote: str, days: int) -> _Notes:
    """Accept a complete offer. Stop at one package even when other benefits are mentioned."""
    if (m := re.fullmatch(
        r"([\w -]{2,45} Scholars)['’] benefits include a stipend, round-trip air travel to [\w -]{2,60}, "
        r"paid summer session tuition, housing, and meal allowance on campus\.", quote,
    )):
        return {"accommodation": (f"{m[1]} · Housing provided", f"{m[1]} 可获住宿"),
                "meals": (f"{m[1]} · Campus meal allowance", f"{m[1]} 可获校内餐补")}
    if re.fullmatch(
        r"(?:Stipend & Support )?[A-Z]{2,10} participants receive a \$[1-9][\d,]* stipend over the course "
        r"of the program, along with housing and meals provided at no cost during their residential stay\.", quote,
    ):
        return {"accommodation": ("Free housing during the residential stay", "驻校期间提供免费住宿"),
                "meals": ("Free meals during the residential stay", "驻校期间提供免费餐食")}
    if re.fullmatch(
        r"(?:Fully Funded Participation )?[A-Z][\w-]{1,24} covers course participation, accommodation, meals and "
        r"travel support for all participants(?:, helping remove financial barriers to attending)?\.", quote,
    ):
        return {"accommodation": ("Housing covered for all participants", "所有学员均获住宿支持"),
                "meals": ("Meals covered for all participants", "所有学员均获餐食支持")}
    if re.fullmatch(
        r"Travel costs to/from ([\w -]{2,45}) will be covered for participants of the programme\. "
        r"Accommodation will be arranged by [A-Z]{2,12} in a shared apartment in \1, with electricity, heating "
        r"and internet included, so students do not need to secure their own short-term housing\. "
        r"Students will receive a stipend intended to cover the cost of that accommodation and basic living "
        r"expenses during the programme\. The amount of the net stipend will therefore vary depending on the cost "
        r"of the accommodation provided and allocated based on availability and personal needs or circumstances\. "
        r"Successful students have the responsibility to acquire any required visas to spend \w+ weeks working "
        r"in [\w -]{2,60} under these conditions\.", quote,
    ):
        return {"accommodation": ("Shared housing arranged · Stipend intended to cover rent and living costs",
                                  "安排合租公寓，津贴用于支付房租和基本生活费")}
    if m := re.fullmatch(
        rf"Participants will receive: A {_MONEY} stipend\. Housing \+ ({_MONEY}) meal card at [\w -]{{2,72}}\.", quote
    ):
        return {"accommodation": ("Housing provided", "提供住宿"), "meals": (f"{m[1]} meal card", f"餐卡 {m[1]}")}
    if m := re.fullmatch(
        rf"Each [A-Z]+ position is full time \(\d+ hours/week maximum\) and provides a total stipend of {_MONEY} "
        rf"over a (\d{{1,2}})-week period and a ({_MONEY}) housing allowance\.", quote
    ):
        if abs(int(m[1]) * 7 - days) <= 2:
            return {"accommodation": (f"Housing allowance {m[2]}", f"住宿补贴 {m[2]}")}
    if m := re.fullmatch(
        rf"Students will receive a total {_MONEY} stipend for the (\d{{1,2}})-week program duration\. "
        r"Students will be housed on campus at no cost and provided with a weekly stipend for food\."
        r"(?: … Funds are available to cover travel costs at the start and end of the program\.)?", quote
    ):
        if abs(int(m[1]) * 7 - days) <= 2:
            return {"accommodation": _FREE_CAMPUS, "meals": ("Weekly food allowance", "提供每周餐补")}
    if re.fullmatch(
        rf"Our [A-Z]+ program includes a stipend and food allowance of {_MONEY}, as well as reasonable "
        r"travel expenses to/from [\w -]{2,45}\.", quote
    ):
        return {"meals": ("Food allowance listed with stipend · No separate amount", "列有津贴和餐补，餐补未单列金额")}
    if re.fullmatch(
        rf"Accepted students receive a {_MONEY} payment, free housing, and reimbursement for round-trip travel "
        r"expenses\. You arrange for your own food and other living expenses\.", quote
    ):
        return {"accommodation": _FREE, "meals": ExpenseNote("Arrange your own meals", "餐食须自行安排")}
    if re.fullmatch(
        r"Admitted students will be provided hotel accommodation, all lunches and a social dinner\. "
        r"Other dinners and travel expenses to and from [\w -]{2,45} will not be covered\.", quote
    ):
        return {"accommodation": ("Hotel accommodation provided", "提供酒店住宿"),
                "meals": ("All lunches and one social dinner · Other dinners at your expense",
                          "提供全部午餐及一次聚餐，其余晚餐自理")}
    if re.fullmatch(
        r"Costs of dorm accommodations will be reimbursed by [A-Z]+, contingent upon attendance\. Students for "
        r"the Summer School are expected to cover the cost of travel\. Lunch each day, as well as coffee and "
        r"snacks at breaks, will be provided during the Summer School, along with at least one dinner during "
        r"the Summer School\.", quote
    ):
        return {"accommodation": ("Dorm costs reimbursed only with attendance", "实际出席后方可报销宿舍费"),
                "meals": ("Daily lunch, refreshments and at least one dinner", "每日午餐、茶歇及至少一次晚餐")}
    if re.fullmatch(r"Waived fees of tuition, registration and on-campus housing\.?", quote):
        return {"accommodation": ("Campus housing fee waived", "免校内住宿费")}
    if re.fullmatch(
        rf"Participants will receive a stipend of {_MONEY}, travel allowances, and apartment-style housing "
        r"on the [\w -]{2,48} campus\.", quote
    ):
        return {"accommodation": ("Campus apartment provided", "提供校内公寓")}
    if re.fullmatch(
        rf"Participants are given a university residence hall room \(single occupancy\) and a modest living "
        rf"allowance of {_MONEY} for the eight-week program \(paid in two disbursements\)\. Travel reimbursements "
        rf"up to {_MONEY} for flights and {_MONEY} for those driving personal vehicles to [\w -]{{2,40}} are provided\.",
        quote,
    ) and 53 <= days <= 56:
        return {"accommodation": ("Single room in university housing", "提供学校宿舍单人间")}
    return {}


def _restricted(quote: str) -> _Notes:
    if m := re.fullmatch(
        r"We offer up to ([1-9]\d?) fully funded scholarships, covering accommodation and travel expenses\.", quote
    ):
        return {"accommodation": (f"Covered for up to {m[1]} scholarship recipients",
                                  f"获奖学金者可获住宿资助，最多 {m[1]} 人")}
    if re.fullmatch(
        rf"Selected participants receive: A summer research stipend of {_MONEY}\. On-campus housing for "
        rf"the duration of the program\. Meal support\. Travel assistance of up to {_MONEY}\.", quote
    ):
        return {"accommodation": ("Campus housing for selected participants throughout", "获选者全程享有校内住宿"),
                "meals": ("Meal support for selected participants", "为获选者提供餐食支持")}
    if re.fullmatch(
        r"No costs for selected students: [A-Z]+ covers travel, accommodation and meals for all selected participants\.",
        quote,
    ):
        return {"accommodation": ("Housing covered for selected participants", "获选者免住宿费"),
                "meals": ("Meals covered for selected participants", "获选者免餐费")}
    return {}


def board_notes(candidate: Candidate, quote: str) -> _Notes:
    """Caller checks the funding citation. Scope may veto an offer but never supplies a new one."""
    terms = financial_terms(candidate)
    if (not current_award(candidate, quote, terms) or
            {terms.accommodation, terms.meals} & {"conflicting", "included", "included_except_weekends"}):
        return {}
    if notes := _stipend_board(candidate, quote):
        return notes
    scope = candidate.funding_scope.strip()
    if (quote == "Travel support, accommodation, and food are provided for successful applicants."
            and scope in ("", quote, "Travel support, accommodation and meals for successful applicants.")
            and terms.support_status == "offered" and not candidate.fee_eur):
        return {"accommodation": ("Housing provided for successful applicants", "录取者可获住宿"),
                "meals": ("Meals provided for successful applicants", "录取者可获餐食")}
    if (quote.endswith("plus a stipend for travel, housing, and food allowance.")
            and terms.accommodation == "conditional" and stipend_and_travel_cap(candidate)[0]):
        return {"meals": ("Additional allowance for food", "另提供餐补"),
                "travel": ("Additional allowance for travel", "另提供差旅补助")}
    if scope and scope != quote and not (scope.endswith(".") and quote.startswith(scope + " ")):
        return {}
    if (terms.support_status == "offered" and terms.travel_support in {"conditional", "offered"}
            and terms.accommodation in {"conditional", "covered"} and (m := re.fullmatch(
                r"(?:With generous funding from the [A-Z][\w -]{1,60} Foundation, )?"
                r"[Aa]ll applicants selected to participate in ([A-Z][a-zA-Z-]{1,40}) will be provided with "
                r"a fee waiver and substantial financial assistance for travel and accommodations?\.", quote,
            )) and re.search(rf"\b{re.escape(m[1])}\b", candidate.title)):
        return {
            "accommodation": ("Housing aid for all admitted applicants · Amount unspecified",
                              "所有录取者均获住宿补助，金额未说明"),
            "travel": ("Travel aid for all admitted applicants · Amount unspecified",
                       "所有录取者均获差旅补助，金额未说明"),
        }
    if terms.support_status == "conditional":
        return _restricted(quote)
    if re.fullmatch(r"accommodation, meals, and transportation from [\w -]{2,36} are provided at no additional cost\.",
                    quote, re.I):
        return {"accommodation": ("No extra charge for housing", "住宿无需另付费"),
                "meals": ("No extra charge for meals", "餐食无需另付费")}
    if candidate.fee_eur or candidate.fee and candidate.fee_eur != 0:
        return {}
    if (quote.endswith("We provide housing: in modern, furnished campus apartments.")
            and stipend_and_travel_cap(candidate)[1]):
        return {"accommodation": ("Furnished campus apartment provided", "提供带家具的校内公寓")}
    return _package(quote, candidate.duration_days)
