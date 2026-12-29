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
GUIDES = (EUROPE, UNDERGRADUATE, ASIA)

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


def select_guide(row: dict, evidence: dict, as_of: str) -> Guide | None:
    """Only restrict discovery here. Never change the site's publication decisions."""
    if (row["application_status"] != "open" or not row["source_url"] or not row["application_deadline"]
            or row["application_deadline"] < as_of or not row["funding_tier"]):
        return None
    if row["type"] == "summer_research_programme":
        if "undergraduate" in row["levels"] and undergraduate_eligible_audience(row["eligibility"]):
            return UNDERGRADUATE
        return None

    countries = set(row["countries"])
    if not countries or _OTHER_SEASON.search(row["title"]):
        return None
    if countries <= _EUROPE and row["type"] == "summer school":
        if row["funding_tier"] in {"funded", "competitive"} and evidence.get("funding", {}).get("url"):
            return EUROPE
    if countries <= _ASIA and row["type"] in {
        "summer school", "research training", "research school", "training school", "short course", "advanced course",
    }:
        fee = evidence.get("fee", {})
        terms = row["financial_terms"]
        if (fee.get("url") and row["fee_eur"] == 0 and terms["fee_status"] == "stated"
                and not terms["fee_options"] and _FREE_REGISTRATION.fullmatch(" ".join(fee["text"].split()))):
            return ASIA
    return None
