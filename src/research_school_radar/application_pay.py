"""Show only documented participant income, with its original unit and conditions."""
from __future__ import annotations

from calendar import month_name
from datetime import date
import re
from urllib.parse import urlsplit

from .application_support import ExpenseNote
from .evidence import evidence_url, supplement_sources
from .financial_normalization import financial_terms, stipend_and_travel_cap
from .funding_edition import STIPEND_PACKAGE, funding_evidence_problem
from .models import Candidate
from .stipend_terms import WEEKS, campus_package, participant_package, stipend_terms
from .urls import safe_external_url


Pay = tuple[str, str]
_NUMBER = r"(?:[1-9]\d{0,2}(?:,\d{3}){1,2}|[1-9]\d{0,6})"
_PRICE = rf"(?:[$€£] ?|(?:USD|EUR|GBP|SGD|JPY|CAD|AUD) ){_NUMBER}(?:\.\d{{2}})?"
# Complete subject, payment and allowed continuation. Never truncate at the
# first currency symbol or confuse an expense budget with a personal award.
_FIXED = re.compile(
    r"(?:(?:Support for Participants |Compensation |Stipends, Lodging, and Travel Expenses: |"
    r"What compensation and benefits does the program provide\? |Stipend & Support )?"
    r"(?:(?:REU |Program |All |UCR )?(?:students|participants|interns) (?:will )?(?:also )?receive:? )"
    r"(?:a (?:total )?stipend of (?P<after>" + _PRICE + r")|a (?:total )?(?P<before>" + _PRICE + r") stipend)"
    r"(?: for (?:the summer|the duration of the program|the (?P<weeks>\d{1,2})-week program(?: duration)?)"
    r"| over the course of the program)?"
    r"(?:\.?|, plus a travel allowance\.|, travel allowances, and apartment-style housing on the [\w -]+ campus\."
    r"| and an ORCA card for [\w -]+ public transportation to use during the internship period\."
    r"|, along with housing and meals provided at no cost during their residential stay\."
    r"|\. Housing \+ " + _PRICE + r" meal card at [\w ]+\."
    r"| Lodging and meals Reimbursement for travel to and from [\w ]+"
    r"|\. Additionally, students receive free housing, travel to/from the REU site, and other benefits\."
    r"| and University housing is provided\. Travel costs to and from [\w ]+ are also covered\. "
    + _PRICE + r" for post-REU conference travel is also available to every participating student\.))", re.I,
)


def _integer(s: str) -> int:
    return int(s.replace(",", ""))


def _weeks(c: Candidate, count: int) -> bool:
    # A Monday–Friday programme can have fewer calendar days than 7 × weeks.
    return 1 <= count <= 16 and bool(c.duration_days and 0 <= 7 * count - c.duration_days <= 6)


def _rates(c: Candidate, q: str) -> Pay | None:
    if m := re.fullmatch(
        rf"Selected students receive an [A-Z]+ scholarship of SGD ({_NUMBER}) per week, totalling SGD ({_NUMBER}) "
        r"for the full programme, subject to compliance with programme requirements\.", q,
    ):
        if c.duration_days and c.duration_days % 7 == 0 and _integer(m[1]) * (c.duration_days // 7) == _integer(m[2]):
            return (f"SGD {m[1]} per week · SGD {m[2]} total if programme requirements are met",
                    f"须满足项目要求 · 奖学金每周 SGD {m[1]}，全程共 SGD {m[2]}")
    if m := re.fullmatch(
        rf"Stipend Each participant will receive ({_NUMBER}) dollars per week during the (\d{{1,2}})-weeks? "
        rf"summer program, that is, \$({_NUMBER}) for the period of the program\.", q,
    ):
        if _weeks(c, int(m[2])) and _integer(m[1]) * int(m[2]) == _integer(m[3]):
            return (f"Stipend of ${m[1]} per week · ${m[3]} for {m[2]} weeks",
                    f"每周 ${m[1]} · {m[2]} 周共 ${m[3]}")
    if m := re.fullmatch(rf"Compensation\s*: stipend provided \(({_PRICE}) per week, for (\d{{1,2}}) weeks\)"
                         r", travel expense covered", q):
        if _weeks(c, int(m[2])):
            return f"{m[1]} per week for {m[2]} weeks", f"每周 {m[1]}，共 {m[2]} 周"
    if m := re.fullmatch(
        rf"Compensation Successful candidates will receive ({_PRICE}) per hour "
        r"\(based on (\d{1,2}(?:\.\d)?) hour work week\) for the duration of the program\.?", q,
    ):
        if 0 < float(m[2]) <= 60:
            return f"{m[1]} per hour · Based on {m[2]} hours a week", f"时薪 {m[1]} · 按每周 {m[2]} 小时计"
    if m := re.fullmatch(rf"Stipend ({_PRICE})/hr currently Duration (\d{{1,2}}) weeks: (.+)", q):
        if (c.start_date and c.end_date and _weeks(c, int(m[2])) and
                m[3] == f"{c.start_date:%B} {c.start_date.day}, {c.start_date.year}- "
                        f"{c.end_date:%B} {c.end_date.day}, {c.end_date.year}."):
            return f"Current rate {m[1]} per hour", f"当前时薪 {m[1]}"
    if m := re.fullmatch(
        r"[\w -]+ accommodation provided free-of-cost\. Salary of (\d{1,3},\d\d) Euro per day "
        r"and at least partial reimbursement of travel costs", q,
    ):
        rate = m[1].replace(",", ".")
        if float(rate) and (not c.funding_scope or f"EUR {rate} per day" in c.funding_scope):
            return f"Salary of €{rate} per day", f"日薪 €{rate}"
    if m := re.fullmatch(
        r"Every selected fellow receives comprehensive financial support - there is no cost to participate\. "
        rf"This includes a monthly stipend of approximately ({_PRICE}) net, fully funded student accommodation "
        r"in [\w -]+, a [\w -]+ public transport card, and reimbursement of travel costs to and from [\w -]+\. "
        r"Visa costs are also covered\. There is no application fee\. Medical insurance is covered as part of your employment\.", q,
    ):
        return f"Net stipend of about {m[1]} per month", f"每月税后津贴约 {m[1]}"
    return None


def _lump_sum(c: Candidate, q: str) -> Pay | None:
    if m := _FIXED.fullmatch(q):
        amount = m["after"] or m["before"]
        if not m["weeks"]:
            return f"{amount} stipend", f"津贴 {amount}"
        if _weeks(c, int(m["weeks"])):
            return f"{amount} for {m['weeks']} weeks", f"{m['weeks']} 周共 {amount}"
    if m := re.fullmatch(
        rf"Our [A-Z]+ program includes a stipend and food allowance of ({_PRICE}), "
        r"as well as reasonable travel expenses to/from [\w -]+\.", q,
    ):
        return f"Stipend and food allowance combined {m[1]}", f"津贴与餐补合计 {m[1]}"
    if m := re.fullmatch(
        rf"Stipend: Participants who complete the program will receive a taxable stipend of ({_PRICE})\.", q,
    ):
        return f"Taxable stipend of {m[1]} on completion", f"完成项目后发放 {m[1]}，须纳税"
    if m := re.fullmatch(
        rf"Funding A ({_PRICE}) stipend will be paid in two equal installments, on ([A-Z][a-z]+) (\d\d?) and "
        r"([A-Z][a-z]+) (\d\d?), (20\d\d)\.", q,
    ):
        if c.start_date and int(m[6]) == c.start_date.year:
            try:
                months = list(month_name)
                days = [date(int(m[6]), months.index(m[n]), int(m[n+1])) for n in (2, 4)]
            except ValueError:
                return None
            if days[0] < days[1]:
                return (f"{m[1]} in two equal payments on {m[2]} {m[3]} and {m[4]} {m[5]}",
                        f"津贴共 {m[1]}，{days[0].month} 月 {days[0].day} 日和 {days[1].month} 月 {days[1].day} 日各发一半")
    if m := re.fullmatch(
        rf"Participants are given a university residence hall room \(single occupancy\) and a modest living allowance "
        rf"of ({_PRICE}) for the ([a-z]+)-week program \(paid in two disbursements\)\. Travel reimbursements "
        rf"up to {_PRICE} for flights and {_PRICE} for those driving personal vehicles to [\w -]+ are provided\.", q,
    ):
        if _weeks(c, WEEKS.get(m[2], 0)):
            return f"Living allowance of {m[1]} in two payments", f"生活津贴共 {m[1]}，分两次发放"
    if m := re.fullmatch(
        rf"Each [A-Z]+ position is full time \(\d{{1,2}} hours/week maximum\) and provides a total stipend of "
        rf"({_PRICE}) over a (\d{{1,2}})-week period and a {_PRICE} housing allowance\.", q,
    ):
        if _weeks(c, int(m[2])):
            return f"{m[1]} for {m[2]} weeks, plus housing allowance", f"{m[2]} 周共 {m[1]}，住宿补贴另计"
    if m := re.fullmatch(r"Scholarship (" + _NUMBER + r") yen will be provided to [\w -]+ Scholars\.", q):
        return f"Scholarship of JPY {m[1]}", f"奖学金 {m[1]} 日元"
    if m := re.fullmatch(r"receive stipends of \$(" + _NUMBER + r") and an allowance for travel expenses "
                         r"within the United States\.", q):
        if c.funding_scope == f"Each GFD Fellow receives a USD {m[1]} stipend and an allowance for US domestic travel.":
            return f"USD {m[1]} stipend", f"津贴 {m[1]} 美元"
    if m := re.fullmatch(r"A stipend of \$ ([1-9]) ,(\d{3}) in addition to travel, air-conditioned campus dorm "
                         r"housing and full meal plan\.", q):
        return f"${m[1]},{m[2]} stipend", f"津贴 ${m[1]},{m[2]}"
    return None


def package_items(c: Candidate, q: str) -> dict[str, Pay]:
    """Keep amounts tied to the benefit they describe in a single offer."""
    if (q == c.funding_scope == c.funding_evidence and c.duration_days
            and (package := campus_package(q, c.duration_days) or participant_package(q)) and stipend_terms(c)):
        return package
    if m := re.fullmatch(
        r"Students will receive a fellowship stipend \(\$(\d{1,3})k - \$(\d{1,3})k\) to cover living expenses and travel\.", q,
    ):
        if 0 < int(m[1]) < int(m[2]):
            span = f"${m[1]},000–${m[2]},000"
            return {
                "pay": (f"{span} for living expenses and travel", f"津贴 {span}，用于生活和差旅"),
                "travel": ExpenseNote("Paid from the fellowship stipend", "差旅费从上述津贴中支出"),
            }
    if m := re.fullmatch(
        rf"[A-Z]+ is a rewarding (\d{{1,2}})-week in-person program, offering a ({_PRICE}) stipend for visiting "
        r"students as well a travel, on-campus housing and meal card\. For UT Austin students, the program offers "
        rf"an additional ({_PRICE}) stipend that does not include housing and meals\.", q,
    ):
        if _weeks(c, int(m[1])):
            return {
                "pay": (f"Visiting students {m[2]} · UT Austin students {m[3]}",
                        f"外校学生 {m[2]} · UT Austin 学生 {m[3]}"),
                "accommodation": ("Visiting students only · Campus housing", "仅外校学生享有校内住宿"),
                "meals": ("Visiting students only · Meal card", "仅外校学生享有餐卡"),
                "travel": ("Travel support listed for visiting students", "官网列明外校学生可获差旅支持"),
            }
    if m := re.fullmatch(
        r"Funding tracks & financial support: ACS Funded Track Funding Sources American Cancer Society "
        r"Intern Positions \d+ Geographic Eligibility Students attending colleges within the Bay Area "
        rf"Intern Stipend ({_PRICE}) stipend awarded after completion of program Housing Assistance No housing "
        r"assistance provided NCI R25 Funded Track Funding Sources National Cancer Institute Intern Positions "
        r"\d+ Geographic Eligibility Students attending colleges outside the Bay Area "
        rf"Intern Stipend ({_PRICE}) stipend awarded after completion of program Housing Assistance "
        rf"({_PRICE}) per student available toward housing Eligibility: (?:Applicants must meet the following criteria: )+"
        r"Be a rising sophomore, junior, or senior undergraduate student, or a student in their final year at a community college\.",
        q,
    ):
        return {
            "pay": (f"After completion · Bay Area colleges (ACS) {m[1]} · Other colleges (NCI R25) {m[2]}",
                    f"完成后发放 · 湾区院校学生（ACS）{m[1]} · 湾区以外院校学生（NCI R25）{m[2]}"),
            "accommodation": (f"No housing assistance for ACS · {m[3]} available for NCI R25",
                              f"ACS 不含住宿补助 · NCI R25 可获 {m[3]} 住宿补助"),
        }
    if m := re.fullmatch(
        r"Students accepted to the [A-Z]{2,12} program will receive the following financial support: "
        rf"Travel cost support \(up ?to ({_PRICE})\)\. Stipend of ({_PRICE})/wk "
        r"\(with the final paycheck dispersed upon receipt of the final research paper\)\. "
        rf"University of ([A-Z][a-z]+(?: [A-Z][a-z]+){{0,3}}) dormitory housing\. Food allowance ({_PRICE})/wk\.?", q,
    ):
        return {
            "pay": (f"{m[2]} per week · Final payment after submission of the research paper",
                    f"每周 {m[2]}，提交研究论文后发放最后一笔款项"),
            "travel": (f"Up to {m[1]}", f"最高 {m[1]}"),
            "accommodation": ("University dormitory housing", "提供大学宿舍"),
            "meals": (f"Food allowance {m[4]} per week", f"每周餐补 {m[4]}"),
        }
    if m := STIPEND_PACKAGE.fullmatch(q):
        return {
            "pay": (f"{m['pay']} for stipend and expenses combined", f"津贴及开支合计 {m['pay']}"),
            "accommodation": ("Free campus housing", "免费校内住宿"),
            "travel": (f"Up to {m['travel']}", f"最高 {m['travel']}"),
        }

    # Omit editorial introductions only before an explicit programme offer.
    # Other awards, a condition or a different year invalidate the paragraph.
    if re.search(r"[$€£]|\b(?:20\d\d|limited|only if|unless|partial|may|might|eligible|conditional|"
                 r"not all|exception|selected|depending|optional|instead|previous|prior|past)\b", q.split("$")[0], re.I):
        return {}
    if m := re.fullmatch(
        r"In addition to research, our program also provides: [\w’ ,]{1,390} "
        r"Summer housing, meals, and travel to and from ([A-Z][a-z]+) "
        rf"({_PRICE}) stipend and flex card Social outings to local destinations, such as [\w ,]+ "
        r"This program is intended for students pursuing PhD programs ?\.", q,
    ):
        return {
            "pay": (f"{m[2]} stipend and a flex card", f"津贴 {m[2]}，另提供 Flex 卡"),
            "accommodation": ("Summer housing provided", "提供暑期住宿"),
            "meals": ("Meals provided", "提供餐食"),
            "travel": (f"Travel to and from {m[1]}", f"提供往返 {m[1]} 的交通"),
        }
    if m := re.fullmatch(
        r"(?:What will you get\? [\w ,!—'-]{1,250}! )?So, as a part of your [A-Z]+ package "
        r"you will not only gain [\w -]{5,100}, but you'll also be afforded a "
        rf"({_PRICE}) stipend and ({_PRICE}) meal allowance ?! We also provide housing in air-condition(?:ed)? "
        r"campus housing and pay for your travel to and from ([A-Z][a-z]+) at the beginning and end of the summer\.", q,
    ):
        return {
            "pay": (f"{m[1]} stipend plus {m[2]} meal allowance", f"津贴 {m[1]}，另有餐补 {m[2]}"),
            "accommodation": ("Air-conditioned campus housing", "提供带空调的校内住宿"),
            "meals": (f"{m[2]} meal allowance", f"餐补 {m[2]}"),
            "travel": (f"Travel to {m[3]} at the start and back at the end", f"承担项目开始和结束时往返 {m[3]} 的交通费"),
        }
    return {}


def _bundle(c: Candidate, q: str) -> Pay | None:
    """Some offers combine support or vary by the participant's own institution."""
    if package := package_items(c, q):
        return package["pay"]
    if m := re.fullmatch(
        rf"With a ({_PRICE}) stipend and immersive training in [\w -]+, this program is an outstanding launchpad "
        r"for students preparing for [\w ,]+[.]", q,
    ):
        return f"{m[1]} stipend", f"津贴 {m[1]}"
    if m := re.fullmatch(
        rf"Accepted students receive a ({_PRICE}) payment, free housing, and reimbursement for round-trip travel "
        r"expenses\. You arrange for your own food and other living expenses\.", q,
    ):
        return f"{m[1]} payment · Food and living expenses at your expense", f"补助 {m[1]} · 餐食及其他生活开支自理"
    if m := re.fullmatch(
        rf"Successful applicants will receive paid round-trip travel to [\w ,]+, on-campus housing for the "
        rf"duration of the school, and a stipend totaling ({_PRICE}) for the ([a-z]+) weeks\.", q,
    ):
        count = WEEKS.get(m[2], 0)
        if count and c.duration_days and abs(c.duration_days - 7 * count) <= 3:
            return f"{m[1]} for {count} weeks", f"{count} 周共 {m[1]}"
    if m := re.fullmatch(
        rf"The ({_PRICE}) stipend is considered a scholarship/fellowship and should be self-reported on your taxes ?\.", q,
    ):
        return f"{m[1]} stipend · Programme asks recipients to report it for tax purposes", f"津贴 {m[1]} · 项目方提示需自行报税"
    if m := re.fullmatch(
        r"Scholars will be housed in private rooms in a student residence in [^.$€]{3,210}\. Financial support "
        rf"Scholars will receive a total stipend of ({_PRICE}) to cover living expenses\.", q,
    ):
        return f"{m[1]} living stipend", f"生活津贴共 {m[1]}"
    if m := re.fullmatch(
        r"Financial Support Accommodation : Accommodation [^$€£]{100,1000}\. Stipend : "
        rf"A stipend of (JPY {_NUMBER}) will be provided and may be used at your discretion "
        r"for meals and personal expenses during your stay in Japan\.", q,
    ):
        return f"{m[1]} · Can be used for meals and personal expenses", f"津贴 {m[1]} · 可用于餐食及个人开支"
    return None


def payment_note(c: Candidate) -> Pay | None:
    """One source-backed payment for the checklist and both catalogue languages."""
    if (c.funding_available is not True or not c.funding_evidence or c.sessions or c.source_conflicts
            or c.fee or c.fee_eur is not None or not c.duration_days
            or not {"salary", "stipend", "scholarship"}.intersection(c.funding_type)
            or c.source_layer == "discovery" and not c.discovery_verified or funding_evidence_problem(c)):
        return None
    origin = supplement_sources(c).get("funding", evidence_url(c, "funding"))
    host = urlsplit(safe_external_url(c.source_url)).hostname
    parts = urlsplit(safe_external_url(origin))
    q = c.funding_evidence.strip()
    if (not host or parts.scheme != "https" or parts.hostname != host or parts.port not in (None, 443)
            or parts.username is not None or c.evidence_excerpts.get("funding", q).strip() != q):
        return None
    if award := stipend_terms(c):
        return award.payment
    scope = c.funding_scope.strip()
    status = financial_terms(c).support_status
    if status == "conditional" and not scope and q.startswith("Selected students receive an "):
        return _rates(c, q)
    if (status != "offered" or not c.start_date or not c.end_date
            or (c.end_date - c.start_date).days + 1 != c.duration_days):
        return None
    if (not scope and c.funding_type == ["salary"] and c.type == "summer_research_programme"
            and (wage := re.fullmatch(r"The successful candidates will be paid a National Living Wage, "
                                     r"plus holiday pay for the (\d+)-week duration of the projects\.", q))
            and 0 <= 7 * int(wage[1]) - c.duration_days <= 2):
        return "National Living Wage plus holiday pay", "按英国国家生活工资标准付薪，另有假期工资"
    stipend, cap = stipend_and_travel_cap(c)
    if stipend:
        if cap and (m := re.search(r"distributed in ([1-9]\d?) payments", q)):
            return f"{stipend} in {m[1]} payments", f"津贴共 {stipend}，分 {m[1]} 次发放"
        if "in two equal payments" in q:
            return f"{stipend} in two equal payments", f"津贴共 {stipend}，分两次等额发放"
        return f"{stipend} stipend", f"津贴 {stipend}"
    if scope and scope != q and not (
        scope.startswith("EUR ") and "Salary of " in q
        or scope.startswith("Each GFD Fellow receives ") and q.startswith("receive stipends of ")
        or scope.startswith("Non-local Scholars may claim ") and q.startswith("Scholars will be housed ")
        or scope == "All participants must arrange their own private health and travel insurance."
    ):
        return None
    return _rates(c, q) or _lump_sum(c, q) or _bundle(c, q)
