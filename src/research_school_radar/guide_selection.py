"""Narrow, evidence-backed views of the already public opportunity directory."""
from __future__ import annotations

from dataclasses import dataclass
import re

from .audience_facets import undergraduate_eligible_audience


@dataclass(frozen=True)
class Guide:
    key: str
    en: str
    zh: str
    anchor: str
    description: str
    description_zh: str

    @property
    def path(self) -> str:
        return f"guides/{self.key}.html"


EUROPE = Guide(
    "europe-summer-schools", "Summer school funding in Europe", "欧洲暑校资助指南", "evidence-funding",
    "Compare European summer schools offering support or competitive awards. Check which fees, meals, accommodation and travel costs you still need to cover.",
    "欧洲哪些暑校有资助？对比项目提供的支持和竞争性奖学金，逐项核对注册费、食宿、往返交通及申请截止日期。",
)
UNDERGRADUATE = Guide(
    "undergraduate-research", "Summer research for undergraduates", "本科生暑期科研项目", "eligibility",
    "Explore summer research programmes that explicitly accept undergraduate applicants. Check study stage, enrolment, residency and funding requirements.",
    "哪些暑期科研项目面向在读本科生？逐项查看就读地区、年级、国籍或居住身份要求，比较资助条件和申请截止日期。",
)
ASIA = Guide(
    "asia-free-registration", "Research schools in Asia with free registration", "亚洲免注册费暑校与科研训练", "evidence-fee",
    "Find schools and short research courses in Asia with an explicit registration fee waiver for all participants. Check separate costs and grants.",
    "查找官网明确免注册费的亚洲暑校与短期科研课程，核对报名要求、差旅和住宿支持，以及申请资助的条件。",
)
WORLDWIDE = Guide(
    "worldwide-applications", "Programmes open to applicants worldwide", "面向全球申请者的科研项目", "eligibility",
    "Find research programmes that explicitly welcome students worldwide. Compare admission priorities, university requirements and separate funding conditions.",
    "哪些短期科研项目明确接受全球申请？核对专业、年级、院校要求和录取优先条件，分清申请资格和资助资格。",
)
GERMANY = Guide(
    "germany-research", "Summer schools and research training in Germany", "德国暑校与科研训练", "eligibility",
    "Compare research placements and short courses held in Germany with published eligibility criteria. Check study level, stipends, travel and accommodation support.",
    "对比在德国举办且有申请条件说明的暑校与短期科研项目，查看申请人群、津贴、差旅和住宿支持及截止日期。",
)
MATH = Guide(
    "mathematics-grants", "Competitive grants for mathematics schools", "数学暑校与科研训练竞争性资助", "evidence-funding",
    "Which mathematics schools offer competitive support? Check academic nominations, country restrictions, partial travel grants and application deadlines.",
    "哪些数学暑校和科研训练项目可以申请资助？核对院系提名、地区限制、差旅补助范围和申请截止日期。",
)
GUIDES = (WORLDWIDE, UNDERGRADUATE, EUROPE, GERMANY, ASIA, MATH)

# The place of attendance is supplied by venue_facets. Leave ambiguous and
# transcontinental labels out rather than inferring a region from a host.
_EUROPE = {
    "Austria", "Belgium", "Bulgaria", "Croatia", "Czechia", "Denmark", "Estonia", "Faroe Islands",
    "Finland", "France", "Germany", "Greece", "Hungary", "Iceland", "Ireland", "Italy", "Latvia",
    "Lithuania", "Luxembourg", "Malta", "Netherlands", "Norway", "Poland", "Portugal", "Romania",
    "Serbia", "Slovakia", "Slovenia", "Spain", "Sweden", "Switzerland", "United Kingdom",
}
_ASIA = {
    "Bangladesh", "Cambodia", "China", "Hong Kong", "India", "Indonesia", "Israel", "Japan", "Jordan",
    "Malaysia", "Nepal", "Pakistan", "Philippines", "Qatar", "Saudi Arabia", "Singapore", "South Korea",
    "Sri Lanka", "Taiwan", "Thailand", "United Arab Emirates", "Uzbekistan", "Vietnam",
}
_OTHER_SEASON = re.compile(r"\b(?:winter|spring|autumn|fall)\s+(?:research\s+)?(?:school|academy|institute)\b", re.I)
_FREE_REGISTRATION = re.compile(
    r"(?:in all cases,? )?(?:(?:there (?:is|are) )?no registration fees?"
    r"|registration is free(?: but (?:compulsory|mandatory))?"
    r"|free registration|registration: free)(?: for all participants)?[.!]?", re.I,
)


# "International" alone also describes US-only enrolment and past cohorts.
# Require an invitation to applicants, not a description of a scholarship.
_WORLDWIDE = re.compile(
    r"(?:^|[.;:!] |even though )(?:the )?(?:(?:programme|program|school|course|applications?) (?:is|are) )?"
    r"open to (?:undergraduate |graduate |upper-level |university |doctoral |research )?"
    r"(?:students|applicants|researchers) (?:of any nationality|from (?:universities worldwide|around the world|"
    r"all countries)|worldwide)\b"
    r"|^(?:undergraduate|graduate|doctoral) students worldwide studying\b", re.I,
)
_RESTRICTED = re.compile(
    r"\b(?:except|excluding|ineligible|not eligible|cannot apply|may not apply|only|restricted to|"
    r"limited to|permanent residents?|(?:citizenship|residency|passport) (?:is )?required|"
    r"(?:must|need to) (?:also )?(?:hold|have) "
    r"(?:a |an )?(?:[\w.-]+ ){0,3}(?:citizenship|passport|residency)|"
    r"(?:must|need to) (?:currently )?be (?:a |an )?(?:[\w.-]+ ){0,3}(?:citizens?|residents?|enrolled|based)|"
    r"(?:enrolled|studying|based|residing) (?:at [^.;]{1,45} )?in (?:the )?(?-i:[A-Z])[\w.-]*|"
    r"worldwide (?:from|at|residing in|with an?))\b", re.I,
)
_APPLICANT = re.compile(
    r"\b(?:applicants?|students?|researchers?|candidates?|doctoral|postdocs?|fellows?|participants?|"
    r"undergraduates?|graduates?|bachelor['’]?s?|master['’]?s?|ph\.?d\.?|professionals?)\b", re.I,
)


def select_guides(row: dict, evidence: dict, as_of: str) -> list[Guide]:
    """An open edition may match several questions, once per guide."""
    if (row["application_status"] != "open" or not row["source_url"] or not row["application_deadline"]
            or row["application_deadline"] < as_of or not row["funding_tier"]):
        return []

    matches = []
    eligibility = " ".join(row["eligibility"].split())
    countries = set(row["countries"])
    funding = evidence.get("funding", {})
    has_support = bool(funding.get("url") and funding.get("text", "").strip())
    if _WORLDWIDE.search(eligibility) and not _RESTRICTED.search(eligibility):
        matches.append(WORLDWIDE)
    if (row["type"] == "summer_research_programme" and "undergraduate" in row["levels"]
            and undergraduate_eligible_audience(row["eligibility"])):
        matches.append(UNDERGRADUATE)
    if _APPLICANT.search(eligibility):
        if countries == {"Germany"}:
            matches.append(GERMANY)
        if (row["type"] in {"summer school", "research training"} and "mathematics" in row["primary_topics"]
                and row["funding_tier"] == "competitive" and has_support):
            matches.append(MATH)

    if not countries or _OTHER_SEASON.search(row["title"]):
        return matches
    if countries <= _EUROPE and row["type"] == "summer school":
        if row["funding_tier"] in {"funded", "competitive"} and has_support:
            matches.append(EUROPE)
    if countries <= _ASIA and row["type"] in {
        "summer school", "research training", "research school", "training school", "short course", "advanced course",
    }:
        fee = evidence.get("fee", {})
        terms = row["financial_terms"]
        if (fee.get("url") and row["fee_eur"] == 0 and terms["fee_status"] == "stated"
                and not terms["fee_options"] and _FREE_REGISTRATION.fullmatch(" ".join(fee["text"].split()))):
            matches.append(ASIA)
    return matches
