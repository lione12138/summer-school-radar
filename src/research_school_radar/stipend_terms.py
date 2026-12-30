"""Shared literal award evidence for extraction, benefit flags and bilingual summaries."""
from __future__ import annotations

from dataclasses import dataclass
import re

from .models import Candidate
from .programme_sessions import FELLOWSHIP_LENGTH

_AMOUNT = r"\$[1-9]\d*(?:,\d{3})*"
_CAMPUS_STIPEND = re.compile(
    rf"Participants will receive a stipend of (?P<pay>{_AMOUNT}) for the summer\. "
    r"Students will also receive compensation for travel to and from (?P<city>[A-Z][a-z]+(?: [A-Z][a-z]+){0,3}) "
    r"for the summer\. On-campus housing and (?P<meals>[1-9]\d{0,2}) on-campus meals will also be provided\."
)
_WEEKLY_MEALS = re.compile(
    rf"Participants receive: A (?P<pay>{_AMOUNT}) stipend for the (?P<weeks>[1-9]\d?)-week program(?:me)?\. "
    r"Free on-campus housing and (?P<meals>[1-9]\d?) meals per week\.? "
    rf"Up to (?P<cap>{_AMOUNT}) in travel funds\.?"
)
RESIDENT_PAY = re.compile(
    rf"Financial support is provided to participants as a stipend or wage in the amount of (?P<pay>{_AMOUNT}) "
    r"\(pre-tax dollars\) for research work during the (?P<weeks>\d{1,2})-week experience\. "
    r"In addition, housing is provided at no cost to the participant\. "
    r"We also arrange the most economical roundtrip travel to the program\."
)
CAMPUS_PAY = re.compile(
    r"(?P<name>[A-Z]{2,10}) participants will receive compensation of (?P<pay>\$[1-9]\d*(?:,\d{3})*) "
    r"for the (?P<weeks>\d{1,2})[- ]week period\. T ?he (?P=name) program(?:me)? will pay for travel "
    r"to/from (?P<campus>[A-Z]{2,10}) at the beginning/end of the summer ?\."
)
COMPETITIVE_BOARD = re.compile(
    r"Competitive stipends are provided to participants plus room and board in a University dormitory\."
)
CAMPUS_SUPPORT = re.compile(
    rf"The program(?:me)? provides financial support of (?P<amount>{_AMOUNT}) for the (?P<weeks>\d{{1,2}})-week period\. "
    r"In addition, it will cover travel expenses and provide a food allowance and free room and board "
    r"on (?P<host>[A-Z][\w -]{1,50})[’']s campus\."
)
RESIDENTIAL_PAY = re.compile(rf"Earn a (?P<pay>{_AMOUNT}) stipend over a (?P<weeks>\d{{1,2}})[- ]week period\.")
COMPLETION = re.compile(rf"({_AMOUNT}) stipend upon successful completion of the program\b")
COMPLETION_ALLOWANCE = re.compile(
    rf"An? (?P<stipend>{_AMOUNT}) stipend upon successful completion of the REU\. "
    r"Housing in (?P<campus>[A-Z]{2,10}) student dorms\. Participants will be housed in "
    r"single or double rooms in the same building\. Partial meal allowance\. "
    r"Dining options on campus are limited during the summer, but participants will receive "
    rf"a small allowance for meals on campus\. Allowance for travel funds up to (?P<travel>{_AMOUNT}) "
    r"roundtrip \(either by land or air\) to attend the REU\."
)
NSF_AUDIENCE = "NSF funding is for U.S. citizens, permanent residents or U.S. nationals."
HOUSING_SUPPORT = re.compile(rf"Scholarship/stipend: ({_AMOUNT}) Housing: Housing support included ?\.")
STIPEND_MINIMUM = re.compile(rf"Stipend of at least ({_AMOUNT})")
COSTS = re.compile(
    r"\bAll costs associated with participation in the (20\d{2}) ([A-Z]+) Cohort "
    r"will be fully covered by ([\w -]{2,70}), including transportation, housing, and meals\."
)
WEEKLY = re.compile(
    rf"Students receive ({_AMOUNT}) weekly stipend, ({_AMOUNT}) weekly for food, "
    rf"up to ({_AMOUNT}) in travel expenses [^.]{{2,100}}, and lodging in the [^.]{{1,40}} dorms\. "
    rf"For the (\d{{1,2}})-week program REU students will be paid a stipend of ({_AMOUNT}) "
    rf"and will be given an additional ({_AMOUNT}) to cover food costs\."
)
GRANT = re.compile(
    rf"Stipend: ({_AMOUNT}) for (\d{{1,2}}) weeks\. Plus free on-campus [^.]{{3,70}} accommodation\. "
    r"Some of the positions will be funded by [^.]{3,200}\. Other applicants [^.]{0,200}will apply for [^.]{1,160}\. "
    r"Department funding may [^.]{5,160}\."
)
LIVING = re.compile(rf"([\w -]{{2,28}}) fellows will receive a stipend of ({_AMOUNT}) to cover summer living expenses")
PAY = re.compile(rf"Participants are compensated approximately ({_AMOUNT}) \(before taxes\) for ([a-z]+) weeks\.")
PAY_MIX = ("The compensation may be all salary or a mixture of salary, housing, "
           "transportation allowance depending on funding source.")
HOUSING = re.compile(
    r"Travel and housing reimbursements vary depending on grant sources\. "
    rf"Housing typically costs about ({_AMOUNT}) for the (?:full period|entire program duration)"
    r"(?: and payments will be accepted in three installments)?\."
)
WEEKS = dict(zip("three four five six seven eight nine ten eleven twelve".split(), range(3, 13)))
FELLOWSHIP_HOUSING = "Institution housing is provided for all Fellowship recipients."
FELLOWSHIP_AWARD = re.compile(
    r"(?P<name>[\w -]{2,70} Fellowship) awards provide a weekly stipend for the "
    r"(?P<minimum>\w+)- to (?P<maximum>\w+)-week program(?:me)?\. "
    rf"The stipend for the summer of (?P<year>20\d\d) is (?P<pay>{_AMOUNT}) per week\."
    r"(?: \( Please note: International students will have a \d+% U\.S\. Federal income tax "
    r"deducted from their stipend payments\.\))? "
    rf"A travel allowance of up to (?P<cap>{_AMOUNT}) is also provided\."
)
LAB_HOUSING = re.compile(
    rf"On-campus housing (?:\(paid by program\) and (?P<summer>{_AMOUNT}) summer stipend"
    rf"|provided, (?P<total>{_AMOUNT}) stipend for (?P<weeks>[a-z]+|\d+) weeks of REU)"
)

# Use the same literal offer for collection and display. A food allowance
# doesn't promise full board, and housing support doesn't promise a room.
REU_APARTMENTS = re.compile(
    rf"Participants in the 10-week program are provided ({_AMOUNT}) stipends, housing in nearby "
    rf"apartments, and ({_AMOUNT}) for food\. In addition, they receive up to ({_AMOUNT}) for documented "
    r"travel expenses \(direct (?:travel only|route from either home or school to begin the program, "
    r"and by direct route to home or school at the end of the program)\)\."
)
REU_EXTRAS = re.compile(
    r"The costs of some optional planned recreational activities \([^)]+\) are borne by the student\."
)
REU_CAMPUS = re.compile(
    rf"A ({_AMOUNT}) stipend for the 10 weeks On-campus housing at ([A-Z]+) "
    rf"Travel support of up to ({_AMOUNT}) to and from the program\b"
)
REU_BOARD_ALLOWANCE = re.compile(
    r"Undergraduate researchers participating in the (?P<tag>[A-Z][A-Z-]{1,16}) program are provided "
    rf"a (?P<stipend>{_AMOUNT}) stipend, a (?P<meals>{_AMOUNT}) meal allowance, on-campus housing, "
    r"and travel to/from the (?P<campus>(?P<host>[A-Z][\w -]{1,48} University) [\w -]{2,48} campus)\."
)
INTERNSHIP_ALLOWANCE = re.compile(
    rf"Internship Stipend: Interns receive a (?P<stipend>{_AMOUNT}) stipend over the (?P<weeks>\d{{1,2}})-week program\. "
    r"(?:Additionally, )?on-campus housing is provided at no cost and interns receive a daily food allowance\. "
    rf"Interns also receive a travel grant up to (?:the amount of )?(?P<travel>{_AMOUNT})"
    r"(?:; [\w ]{2,50} assist in planning travel to and from [\w -]{2,50})?\."
)
REU_TRAVEL = re.compile(
    rf"\bProgram Benefits: (?P<weeks>\d{{1,2}})-week summer research (?P<stipend>{_AMOUNT}) stipend "
    rf"Travel \(up to (?P<travel>{_AMOUNT}) travel allowance\) and (?P<campus>[A-Z]+) housing provided "
    r"Accommodation will be provided in (?P=campus) apartments\.$"
)
SELF_PAID_MEALS = "Meals will not be provided or covered by the program."
STATION_STIPEND = re.compile(
    rf"All ([\w -]{{2,64}}) participants receive a paid summer appointment for the full 11-week program\. "
    rf"The ({_AMOUNT}) stipend is designed to [^.]+\."
)
STATION_HOUSING = re.compile(
    r"each student receives housing support for both the ([\w-]+)-based program activities "
    r"and their summer station placement\."
    r"(?: Housing may include university residence halls, Branch Experiment Station housing, apartments, "
    r"shared rentals, or other approved accommodations\. Program staff work closely with students and station "
    r"personnel to identify housing options that are safe, affordable, and convenient\. "
    r"(?:Image ){0,2}Transportation Support Getting Where You Need to Go "
    r"(?P<travel>Participants receive a travel allowance to help offset transportation costs associated with the program\. "
    r"Support is intended to assist with travel to and from \1, transportation to assigned Branch Experiment Stations, "
    r"and local travel related to research and program activities\.))?"
)


def weekly_totals_match(award: re.Match, days: int) -> bool:
    weekly, food, _, weeks, total, meals = (int(n.replace(",", "").lstrip("$")) for n in award.groups())
    return (3 <= weeks <= 16 and abs(days - weeks * 7) <= 2
            and weekly * weeks == total and food * weeks == meals)


@dataclass(frozen=True, slots=True)
class StipendTerms:
    en: str
    zh: str
    accommodation: str = "unknown"
    meals: str = "unknown"
    travel: str = "unknown"
    variable_composition: bool = False
    # Keep payment separate from the other benefits at the point where the
    # whole offer is checked. Consumers must not mine the summary for numbers.
    payment: tuple[str, str] | None = None


def _stipend(amount: str) -> tuple[str, str]:
    return f"{amount} stipend", f"津贴 {amount}"


def participant_package(quote: str) -> dict[str, tuple[str, str]]:
    """Only the student stipend counts as pay. Supplies are a separate, capped budget."""
    offer, _, extras = quote.partition(". ")
    if m := re.fullmatch(
        rf"Students in the [A-Z][\w &-]{{3,80}} \(([A-Z]{{2,12}})\) will receive a ({_AMOUNT}) stipend "
        r"\(before taxes\)(?: to support their participation in the program(?:me)?)?", offer,
    ):
        travel = re.fullmatch(
            rf"The {m[1]} will (?:also )?cover housing, (?:expenses related (?:to )?program(?:me)? activities, )?"
            r"round[- ]trip travel to and from ([A-Z][\w'-]+(?: [A-Z][\w'-]+){0,3})\.", extras,
        )
        if travel:
            return {
                "pay": (f"{m[2]} stipend before tax", f"税前津贴 {m[2]}"),
                "accommodation": ("Housing covered", "提供住宿"),
                "travel": (f"Round-trip travel to {travel[1]} covered", f"承担往返 {travel[1]} 的交通费"),
            }
    if m := re.fullmatch(
        rf"[A-Z][A-Za-z]{{1,15}} scholars will receive a ({_AMOUNT}) stipend, a budget of up to ({_AMOUNT}) "
        r"for project supplies, and on-campus housing(?: for the duration of the program(?:me)?)?\.", quote,
    ):
        return {
            "pay": _stipend(m[1]),
            "supplies": (f"Separate project supplies budget up to {m[2]}", f"另有项目耗材预算，上限 {m[2]}"),
            "accommodation": ("Campus housing provided", "提供校内住宿"),
        }
    return {}


def campus_package(quote: str, days: int) -> dict[str, tuple[str, str]]:
    """A fixed number of campus meals is not a weekly rate or unlimited board."""
    if m := _CAMPUS_STIPEND.fullmatch(quote):
        if int(m["meals"]) <= 3 * days:
            return {
                "pay": _stipend(m["pay"]),
                "accommodation": ("Campus housing provided", "提供校内住宿"),
                "meals": (f"{m['meals']} campus meals in total", f"校内供餐共 {m['meals']} 餐"),
                "travel": (f"Travel allowance to and from {m['city']}", f"提供往返 {m['city']} 的交通补助"),
            }
    if m := _WEEKLY_MEALS.fullmatch(quote):
        if int(m["meals"]) <= 21 and 0 <= 7 * int(m["weeks"]) - days <= 3:
            return {
                "pay": (f"{m['pay']} for {m['weeks']} weeks", f"{m['weeks']} 周共 {m['pay']}"),
                "accommodation": ("Free campus housing", "免费校内住宿"),
                "meals": (f"{m['meals']} meals per week", f"每周 {m['meals']} 餐"),
                "travel": (f"Travel support up to {m['cap']}", f"差旅支持最高 {m['cap']}"),
            }
    return {}


RESIDENTIAL_OFFER = re.compile(
    r"Housing is provided to the students free of charge in a dormitory room nearby the [\w-]+\. "
    r"Travel from the student's university or home city to (?P<city>[A-Z][\w -]{2,45}) is also provided\. "
    rf"The stipend for the summer is (?P<pay>{_AMOUNT}) with an additional meal allowance\."
)
PAID_HOUSING = re.compile(
    r"\bAll [A-Z -]{2,30} students will live in [^.]{0,60}on-campus [^.]{3,65}\. "
    r"The program will reserve and pay for the housing directly\."
)
STUDENT_ALLOWANCE = "students will receive a stipend, travel support, and a food allowance."


def stipend_terms(c: Candidate) -> StipendTerms | None:
    """Use the published total only when the rest of the recorded offer agrees."""
    # Fee-only projections have no edition against which to verify an award.
    if (not isinstance(c, Candidate) or c.funding_available is not True or "stipend" not in c.funding_type
            or c.fee or c.fee_eur is not None or not c.duration_days):
        return None
    quote = c.funding_evidence
    if not c.start_date:
        if (c.flexible_research_dates and not c.end_date and not c.sessions and c.deadline
                and c.type == "summer_research_programme" and c.funding_scope == FELLOWSHIP_HOUSING
                and (award := FELLOWSHIP_AWARD.fullmatch(quote))
                and c.title.endswith(f"{award['name']} {award['year']}") and c.deadline.year == int(award["year"])
                and (length := FELLOWSHIP_LENGTH.fullmatch(c.duration_evidence))
                and WEEKS.get(award["minimum"]) == int(length[1]) == c.duration_days / 7
                and WEEKS.get(award["maximum"]) == int(length[2]) > int(length[1])):
            payment = (f"{award['pay']} per week", f"每周 {award['pay']}")
            if tax := re.search(r"International students will have a (\d+%) U\.S\. Federal income tax", quote):
                payment = (f"{payment[0]} · {tax[1]} withheld for international students",
                           f"{payment[1]} · 国际学生预扣 {tax[1]} 美国联邦所得税")
            return StipendTerms(
                f"{award['pay']} weekly stipend · Housing provided · Travel allowance up to {award['cap']}",
                f"每周津贴 {award['pay']} · 提供住宿 · 交通补助最高 {award['cap']}",
                accommodation="covered", travel="offered", payment=payment,
            )
        return None
    if (c.type == "summer_research_programme" and "travel support" in c.funding_type
            and quote == c.funding_scope and (award := CAMPUS_PAY.fullmatch(quote))
            and abs(int(award["weeks"]) * 7 - c.duration_days) <= 3):
        return StipendTerms(
            f"{award['pay']} compensation · Round-trip travel covered",
            f"报酬 {award['pay']} · 提供往返交通", travel="covered",
            payment=(f"{award['pay']} for {award['weeks']} weeks", f"{award['weeks']} 周共 {award['pay']}"),
        )
    if (c.type == "summer_research_programme" and not c.funding_scope and not c.source_conflicts
            and not c.sessions and c.end_date and (c.end_date - c.start_date).days + 1 == c.duration_days
            and set(c.funding_type) == {"stipend", "housing", "travel support", "meal support"}):
        if ((offer := RESIDENTIAL_OFFER.fullmatch(quote)) and c.location == offer["city"]
                and c.mode_evidence.startswith(quote)):
            return StipendTerms(
                f"{offer['pay']} stipend · Free housing · Travel to {c.location} · Meal allowance",
                f"津贴 {offer['pay']} · 免费住宿 · 提供前往 {c.location} 的交通及餐费补助",
                accommodation="covered", travel="offered", payment=_stipend(offer["pay"]),
            )
        if quote == STUDENT_ALLOWANCE and PAID_HOUSING.fullmatch(c.mode_evidence):
            return StipendTerms(
                "Stipend · Campus housing covered · Travel support · Food allowance",
                "提供津贴、校内住宿、差旅支持及餐费补助", accommodation="covered", travel="offered",
            )
    if c.type == "summer_research_programme" and "housing" in c.funding_type:
        if (quote == c.funding_scope and not c.sessions and not c.source_conflicts
                and c.end_date and (c.end_date - c.start_date).days + 1 == c.duration_days
                and (package := participant_package(quote))
                and set(c.funding_type) == ({"stipend", "housing", "travel support"} if "travel" in package
                                             else {"stipend", "housing"})):
            return StipendTerms(
                " · ".join(en for en, _ in package.values()), " · ".join(zh for _, zh in package.values()),
                accommodation="covered", travel="offered" if "travel" in package else "unknown",
                payment=package["pay"],
            )
        if (quote == c.funding_scope and not c.sessions and not c.source_conflicts
                and {"meal support", "travel support"} <= set(c.funding_type)
                and c.end_date and (c.end_date - c.start_date).days + 1 == c.duration_days
                and (package := campus_package(quote, c.duration_days))):
            return StipendTerms(
                " · ".join(en for en, _ in package.values()), " · ".join(zh for _, zh in package.values()),
                accommodation="covered", travel="offered", payment=package["pay"],
            )
        if (quote == c.funding_scope and (award := RESIDENT_PAY.fullmatch(quote))
                and abs(int(award["weeks"]) * 7 - c.duration_days) <= 3):
            return StipendTerms(
                f"{award['pay']} before tax · Housing covered · Round-trip travel arranged",
                f"税前报酬 {award['pay']} · 免费住宿 · 安排往返交通",
                accommodation="covered", travel="offered",
                payment=(f"{award['pay']} before tax for {award['weeks']} weeks",
                         f"{award['weeks']} 周税前共 {award['pay']}"),
            )
        if (c.funding_scope == NSF_AUDIENCE and NSF_AUDIENCE in c.eligibility
                and (award := COMPLETION_ALLOWANCE.fullmatch(quote))
                and "travel support" in c.funding_type and c.organizer == c.location
                and c.organizer in c.duration_evidence):
            return StipendTerms(
                f"{award['stipend']} stipend on completion · US citizenship, national or permanent resident status "
                f"required for NSF funding · Dorm housing · Partial meal allowance · Travel up to {award['travel']}",
                f"完成项目后发放 {award['stipend']} 津贴 · NSF 资助仅限美国公民、美国国民或永久居民"
                f" · 提供宿舍和部分餐补 · 差旅补助上限 {award['travel']}",
                "covered", "unknown", "offered",
                payment=(f"{award['stipend']} on completion · NSF funding requires US citizenship, national "
                         "or permanent resident status",
                         f"完成后发放 {award['stipend']} · NSF 资助限美国公民、美国国民或永久居民"),
            )
        if quote == c.funding_scope and (award := HOUSING_SUPPORT.fullmatch(quote)):
            return StipendTerms(f"{award[1]} stipend · Housing support included",
                                f"津贴 {award[1]} · 含住宿支持", "conditional")
        if quote == c.funding_scope and COMPETITIVE_BOARD.fullmatch(quote):
            return StipendTerms(
                "Competitive stipend and campus room and board · Amount not stated",
                "竞争性津贴及校内食宿支持 · 金额未说明",
                accommodation="conditional", meals="conditional",
            )
        if (quote == c.funding_scope and (award := CAMPUS_SUPPORT.fullmatch(quote))
                and award["host"] == c.organizer and abs(int(award["weeks"]) * 7 - c.duration_days) <= 3):
            return StipendTerms(
                f"{award['amount']} financial support · Travel, campus room and board covered · Food allowance",
                f"资助总额 {award['amount']} · 另提供交通、校内食宿和餐补",
                accommodation="covered", meals="covered", travel="offered",
                payment=(f"{award['amount']} for {award['weeks']} weeks", f"{award['weeks']} 周共 {award['amount']}"),
            )
        if (not c.funding_scope and (award := INTERNSHIP_ALLOWANCE.fullmatch(quote))
                and abs(c.duration_days - int(award["weeks"]) * 7) <= 3):
            return StipendTerms(
                f"{award['stipend']} stipend · Free campus housing · Daily food allowance · Travel up to {award['travel']}",
                f"津贴 {award['stipend']} · 免费校内住宿 · 每日餐补 · 差旅补助上限 {award['travel']}",
                "covered", "unknown", "offered",
                payment=_stipend(award["stipend"]),
            )
        if (c.funding_scope == SELF_PAID_MEALS and (award := REU_TRAVEL.search(quote))
                and award["campus"] in c.duration_evidence and abs(c.duration_days - int(award["weeks"]) * 7) <= 3):
            return StipendTerms(
                f"{award['stipend']} stipend · Apartment provided · Travel up to {award['travel']} · Meals at your expense",
                f"津贴 {award['stipend']} · 提供公寓 · 差旅补助上限 {award['travel']} · 餐食自理",
                "covered", "not_covered", "offered",
                payment=_stipend(award["stipend"]),
            )
        if (quote == c.funding_scope and (award := REU_BOARD_ALLOWANCE.fullmatch(quote))
                and f"({award['tag']})" in c.title and award["campus"] == c.location
                and award["host"] == c.organizer):
            return StipendTerms(
                f"{award['stipend']} stipend · {award['meals']} meal allowance · "
                "Campus housing and round-trip travel provided",
                f"津贴 {award['stipend']} · 餐补 {award['meals']} · 提供校内住宿和往返交通",
                "covered", "unknown", "offered",
                payment=_stipend(award["stipend"]),
            )
        if quote == c.funding_scope and (award := LAB_HOUSING.fullmatch(quote)):
            weeks = award["weeks"]
            if weeks:
                count = int(weeks) if weeks.isdigit() else WEEKS.get(weeks, 0)
                if not 3 <= count <= 16 or abs(c.duration_days - count * 7) > 2:
                    return None
            amount = award["summer"] or award["total"]
            return StipendTerms(f"{amount} summer stipend · Campus housing provided",
                                f"暑期津贴 {amount} · 提供校内住宿", "covered", payment=_stipend(amount))
        if (66 <= c.duration_days <= 70 and (award := REU_APARTMENTS.fullmatch(quote))
                and REU_EXTRAS.fullmatch(c.funding_scope)):
            return StipendTerms(
                f"{award[1]} stipend · Nearby apartment provided · {award[2]} food allowance · "
                f"Documented direct travel up to {award[3]} · Some optional activities at your expense",
                f"津贴 {award[1]} · 提供附近公寓 · 餐补 {award[2]} · 直达差旅凭票报销，最高 {award[3]} · 部分自选活动自费",
                "covered", "unknown", "conditional",
                payment=_stipend(award[1]),
            )
        if (66 <= c.duration_days <= 70 and quote == c.funding_scope and (award := REU_CAMPUS.fullmatch(quote))
                and f"@{award[2]})" in c.summary):
            return StipendTerms(
                f"{award[1]} stipend · Campus housing provided · Round-trip travel support up to {award[3]}",
                f"津贴 {award[1]} · 提供校内住宿 · 往返差旅补助上限 {award[3]}",
                "covered", "unknown", "offered",
                payment=_stipend(award[1]),
            )
        if (75 <= c.duration_days <= 79 and (award := STATION_STIPEND.fullmatch(quote))
                and f'"{award[1]}"' in c.title and (housing := STATION_HOUSING.fullmatch(c.funding_scope))
                and f"orientation in {housing[1]} " in c.duration_evidence):
            travel = bool(housing["travel"])
            return StipendTerms(
                f"{award[2]} stipend · Housing assistance for activities in {housing[1]} and at the field station"
                + (" · Travel allowance for programme activities" if travel else ""),
                f"津贴 {award[2]} · 在 {housing[1]} 参加活动和驻站研究期间提供住房补助"
                + (" · 提供项目相关交通补助" if travel else ""),
                "conditional", travel="offered" if travel else "unknown",
            )
    if (c.type == "summer_research_programme" and c.funding_scope == quote
            and (award := STIPEND_MINIMUM.fullmatch(quote))):
        return StipendTerms(f"Stipend of at least {award[1]}", f"津贴至少 {award[1]}")
    if not c.funding_scope and (award := LIVING.fullmatch(quote)) and award[1] in c.title:
        living = (f"{award[2]} summer living stipend", f"暑期生活津贴 {award[2]}")
        return StipendTerms(*living, payment=living)
    if not quote or quote.replace(" … ", " ") != c.funding_scope.replace(" … ", " "):
        return None
    if c.type == "summer_research_programme" and " Undergraduate Research Experience" in c.title:
        provider = c.title.partition(" Undergraduate Research Experience")[0]
        label, _, amount = quote.partition(": ")
        if (re.fullmatch(rf"(?:Students|Participants) participating in the {re.escape(provider)} URE Program(?:me)? receive",
                         label) and (award := RESIDENTIAL_PAY.fullmatch(amount))
                and abs(int(award["weeks"]) * 7 - c.duration_days) <= 3):
            total = (f"{award['pay']} total stipend", f"津贴共计 {award['pay']}")
            return StipendTerms(*total, payment=total)
    first, _, last = quote.partition(" … ")
    if ((costs := COSTS.fullmatch(first)) and (award := COMPLETION.fullmatch(last))
            and int(costs[1]) == c.start_date.year and f"({costs[2]})" in c.title and costs[3] == c.organizer):
        return StipendTerms(
            f"Travel, housing and meals covered · {award[1]} stipend on successful completion",
            f"提供差旅、住宿和餐食 · 顺利完成项目后发放 {award[1]} 津贴",
            "covered", "covered", "offered",
            payment=(f"{award[1]} on successful completion", f"顺利完成项目后发放 {award[1]}"),
        )
    if (award := WEEKLY.fullmatch(quote)) and weekly_totals_match(award, c.duration_days):
        return StipendTerms(
            f"{award[5]} stipend · {award[6]} food allowance · Campus housing · Travel up to {award[3]}",
            f"津贴 {award[5]} · 餐补 {award[6]} · 提供校内住宿 · 差旅补助上限 {award[3]}",
            "covered", "unknown", "offered",
            payment=(f"{award[1]} per week · {award[5]} total for {award[4]} weeks",
                     f"每周 {award[1]} · {award[4]} 周共 {award[5]}"),
        )
    if (award := GRANT.fullmatch(quote)) and abs(int(award[2]) * 7 - c.duration_days) <= 2:
        return StipendTerms(
            f"{award[1]} stipend and campus housing · Some applicants must apply separately for funding",
            f"津贴 {award[1]} 和校内住宿 · 部分申请者需另行申请资助",
            "conditional",
            payment=(f"{award[1]} for {award[2]} weeks · Some applicants must apply separately for funding",
                     f"{award[2]} 周共 {award[1]} · 部分申请者须另行申请资助"),
        )
    if ((pay := PAY.match(first)) and (housing := HOUSING.fullmatch(last))
            and first[pay.end():] == " " + PAY_MIX
            and 0 <= WEEKS.get(pay[2], 0) * 7 - c.duration_days <= 2):
        return StipendTerms(
            f"Total pay about {pay[1]} before tax, possibly including housing or travel · Housing costs about {housing[1]}",
            f"税前总报酬约 {pay[1]}，可能包含住宿或差旅补贴 · 住宿约 {housing[1]}",
            "conditional", "unknown", "conditional", variable_composition=True,
            payment=(f"About {pay[1]} before tax, possibly including housing or travel",
                     f"税前总报酬约 {pay[1]}，可能包含住宿或差旅补贴"),
        )
    return None
