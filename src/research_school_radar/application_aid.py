"""Explicit terms of an award, never conditions for admission to the programme."""
from __future__ import annotations

from calendar import monthrange
import re
from urllib.parse import urlsplit

from .applicant_evidence import funding_terms_origin
from .application_support import NEED_BASED_TRAVEL, current_award
from .evidence import document_key, evidence_url, supplement_sources
from .financial_evidence import PARTNER_WAIVER
from .financial_normalization import financial_terms
from .funding_edition import funding_evidence_problem
from .models import Candidate
from .stipend_terms import NSF_AUDIENCE
from .urls import safe_external_url


_AWARDS = {
    "funding": "资助", "financial aid": "经济资助", "travel grants": "差旅补助",
    "scholarships": "奖学金", "stipends": "津贴",
}
_AWARD = "|".join(_AWARDS)
_PARTNER = r"students (?:from|at) (?:the project['’]s )?partner (?:universities|institutions)"
_AUDIENCE = {
    "US citizens": "美国公民",
    "US citizens or permanent residents": "美国公民或永久居民",
    "US permanent residents": "美国永久居民",
    "students enrolled at a US university": "在美国高校就读的学生",
}


def _limited_award(quote: str) -> tuple[str, str] | None:
    """Keep alternative routes and priorities attached to the specific award."""
    text = " ".join(quote.split()).replace(" .", ".").removesuffix(".")
    if re.fullmatch(
        r"(?:(?:[A-Z][\w'-]* ){1,5}University will pay for lodging, instruction, and course materials\. )?"
        r"A limited amount of travel support is available for special situations where a participant is accepted "
        r"but lacks funding or for participants from school districts and state government", text,
    ):
        return ("Limited travel aid for admitted participants without funding or participants from school districts "
                "and state government", "差旅补助有限，面向获录取但缺经费者，或来自学区、州政府的参与者")
    if NEED_BASED_TRAVEL.fullmatch(text):
        return ("Applicants who need help to attend may request a scholarship for registration, travel or both",
                "如无资助可能无法参加，可申请注册费或差旅费补助，也可同时申请两项")
    if re.fullmatch(
        r"A limited number of grants are available to support the attendance of selected participants, "
        r"with priority given to participants from developing countries", text,
    ):
        return ("Limited attendance grants · Priority for participants from developing countries",
                "参会资助名额有限，来自发展中国家的参与者优先")
    return None


def _award_selection(c: Candidate, quote: str) -> tuple[str, str] | None:
    """Selection criteria on the same dated call as the grant, never admission restrictions."""
    if (c.source_layer != "1" or not c.programme_key or c.registry_id != c.source_url
            or not c.start_date or not c.end_date or not c.deadline or c.deadline >= c.start_date
            or not c.duration_evidence or not c.deadline_evidence
            or c.funding_scope not in ("", quote)
            or any(c.evidence_sources.get(field) != c.source_url for field in (
                "start_date", "end_date", "deadline", "funding_evidence", "funding_available", "funding_type",
            ))
            or not current_award(c, quote, financial_terms(c))):
        return None
    if m := re.fullmatch(
        r"Travel grants and registration fee waivers are available for participants\. "
        r"Selection of awardees is handled directly by the organizers\. ([A-Z]{2,12}) travel grants and "
        r"registration fee waivers are allocated on the basis of the quality of the submitted abstract\. "
        r"Applicants do not need to apply separately for these but should indicate on the registration form "
        r"if they wish to be considered\.", quote,
    ):
        return (f"{m[1]} travel grants and registration fee waivers depend on abstract quality · "
                "Request consideration when registering, no separate application",
                f"{m[1]} 差旅补助和注册费减免均按摘要质量评选，需在注册表中注明意向，无需另行申请")
    if m := re.fullmatch(
        r"This year again, ([A-Z]{2,12}) will offer several grants covering all or part of the registration fee\. "
        r"They will be awarded on the basis of scientific quality and the potential of the applications\.", quote,
    ):
        return (f"{m[1]} full or partial registration grants depend on scientific quality and proposal potential",
                f"{m[1]} 按申请的学术质量和潜力评选，可补助全部或部分注册费")
    if quote == (
        "Participants, however, will be responsible for covering their travel expenses "
        "(in cases of hardship these can be covered by a limited number of scholarships)."
    ):
        return ("Limited scholarships may cover travel in cases of financial hardship",
                "经济困难者可争取差旅奖学金，名额有限")
    if quote == (
        "Funding to cover accommodation will be available, with particular attention to underrepresented groups "
        "and gender equality."
    ):
        return ("Accommodation funding gives particular consideration to underrepresented groups and gender equality",
                "住宿资助评选特别关注代表性不足的群体和性别平等")
    # The stay can include a checkout day after teaching finishes.
    start, end = c.start_date, c.end_date
    if (start.month == end.month and start.year == end.year and c.duration_days == 4
            and end.day < monthrange(end.year, end.month)[1] and c.fee_eur == 0
            and re.fullmatch(
                r"There are no registration fees associated with the summer school\. Refreshments and lunches "
                r"during the workshop as well as accommodation \(incl\. breakfast\) for four nights "
                rf"\({start:%B} {start.day}-{end.day + 1}, {start.year}\) for early-career participants will be "
                r"covered by the [A-Z ]{2,30}\. Participants are asked to make their own travel arrangements "
                r"and cover their travel costs to and from [\w -]{2,60}\.", quote,
            )):
        return ("Early-career participants receive refreshments, lunches and four nights with breakfast · Travel self-paid",
                "为职业早期参与者提供茶点、午餐和 4 晚含早餐的住宿，差旅自理")
    return None


def _restriction(quote: str) -> tuple[str, str] | None:
    # Match the complete statement, including alternative categories. A preference,
    # local travel route or a nationality clause for the school itself is not a limit.
    text = " ".join(quote.split()).replace(" .", ".").removesuffix(".")
    text = re.sub(r"^(?:The program(?:me)? is open|Open) to (?:applicants|students) worldwide\. ", "", text)
    us = text.replace("U.S.", "US")
    if us == NSF_AUDIENCE.replace("U.S.", "US").removesuffix("."):
        return ("NSF funding requires US citizen, permanent resident or US national status",
                "NSF 资助要求美国公民、永久居民或美国国民身份")
    if m := re.fullmatch(r"((?!NON-|NOT-)[A-Z]{2,10})-funded applicants must be (.+)", us):
        if group := _AUDIENCE.get(m[2]):
            return f"{m[1]} funding restricted to {m[2]}", f"{m[1]} 资助仅限{group}"
    if m := re.fullmatch(rf"({_AWARD}) (?:is|are) (?:open only|restricted|limited) to (.+)", us, re.I):
        zh = _AWARDS[m[1].lower()]
        if group := _AUDIENCE.get(m[2]):
            return f"{m[1]} restricted to {m[2]}", f"{zh}仅限{group}"
        if re.fullmatch(_PARTNER, m[2], re.I):
            return f"{m[1]} restricted to partner institution students", f"{zh}仅限合作院校学生"
    if re.fullmatch(rf"Only {_PARTNER} are eligible for funding", text, re.I):
        return "Funding restricted to partner institution students", "资助仅限合作院校学生"
    if m := re.fullmatch(
        rf"Who can receive ([A-Z]{{2,10}}) funding\? Only {_PARTNER}\. "
        r"The \1 covers travel and stay \(accommodation\) for about \d+[–-]\d+ students; meals are not covered",
        text,
    ):
        return (f"{m[1]} travel and accommodation aid restricted to students at project partner universities "
                "· Award not guaranteed", f"{m[1]} 差旅及住宿资助仅限项目合作院校学生，符合条件也不保证获资助")
    if (m := PARTNER_WAIVER.fullmatch(text + ".")) and re.fullmatch(r"[A-Z][A-Za-z0-9]{1,35}", m[1]):
        return (f"Tuition and registration fee waiver for students at {m[1]} partner or invited institutions",
                f"学费和注册费减免适用于 {m[1]} 合作院校或受邀院校的学生")
    if re.fullmatch(
        r"Only participants from developing countries \(as defined by the IMU classification ?\) are eligible for funding"
        r"(?:\. When you apply, you will be asked for an estimate of the cost of your trip\. Requests in excess of "
        r"€[\d,]+ will only be considered in exceptional circumstances\. In all cases, partial funding may be granted)?",
        text,
    ):
        return ("Funding restricted to participants from IMU-listed developing countries",
                "资助仅限来自 IMU 所列发展中国家的参与者")
    if m := re.fullmatch(
        r"(?:Accommodation and meals will be provided, but delegates will have to cover the cost for their travel "
        r"to [\w -]{2,50}\. )?([A-Z]{2,10}) travel bursaries are available to students from low-GDP countries", text,
    ):
        return (f"Students from low-GDP countries may qualify for {m[1]} travel bursaries",
                f"来自低 GDP 国家的学生可申请 {m[1]} 差旅补助")
    return None


def _citation(c: Candidate, field: str) -> str:
    url = supplement_sources(c).get(field, evidence_url(c, field))
    source = urlsplit(safe_external_url(c.source_url))
    parts = urlsplit(safe_external_url(url))
    if (not source.hostname or parts.hostname != source.hostname
            or any(p.scheme != "https" or p.username is not None or p.port not in (None, 443) for p in (source, parts))):
        return ""
    if field == "funding" and any(
        document_key(c.evidence_sources.get(key, url)) != document_key(url)
        for key in ("funding", "funding_evidence", "funding_scope", "funding_available", "funding_type")
    ):
        return ""
    return url


def aid_restriction(c: Candidate) -> tuple[str, str, str] | None:
    if (c.funding_available is not True or c.source_conflicts or c.sessions or funding_evidence_problem(c)
            or c.source_layer == "discovery" and not c.discovery_verified):
        return None
    excerpt = c.evidence_excerpts.get("eligibility", "")
    # Registered single-page calls can store the literal eligibility extract
    # directly. Never parse an editorial summary or slice a longer statement.
    if (not excerpt and c.source_layer == "1" and c.programme_key and c.registry_id == c.source_url
            and c.evidence_sources.get("eligibility") == c.source_url):
        excerpt = c.eligibility
    scope = c.evidence_excerpts.get("funding_scope", "")
    if (c.evidence_excerpts.get("funding", c.funding_evidence) != c.funding_evidence
            or c.funding_scope and c.funding_scope not in {scope, c.funding_evidence}):
        return None
    quotes = []
    # A verified discovery page alone does not establish the origin of a quote.
    if c.source_layer != "discovery" or c.evidence_excerpts.get("funding"):
        quotes.append(("funding", c.funding_evidence))
    if excerpt and excerpt == c.eligibility:
        quotes.append(("eligibility", excerpt))
    if scope and scope != c.funding_evidence:
        if scope != c.funding_scope or c.source_layer != "1":
            return None
        if (scope in c.eligibility and not re.search(r"\b(?:except|previously|last year|no longer|20\d{2})\b",
                                                     c.eligibility, re.I)
                and c.evidence_sources.get("funding_scope") == c.evidence_sources.get("eligibility") == c.source_url):
            quotes.append(("funding", scope))
        elif not (re.search(rf"only available to {_PARTNER}\b", scope) and "partner universities" in c.funding_evidence):
            return None
    hits = set()
    for field, quote in quotes:
        note = _restriction(quote)
        if field == "eligibility" and funding_terms_origin(c):
            note = (
                "SSRP-Amgen and Stanford Medicine Dean’s Office funding · US citizens or permanent residents "
                "at accredited four-year institutions in the US, Puerto Rico or other US territories · "
                "GPA 3.2+ · Check year of study and PhD plans (MD/PhD in exceptional cases)",
                "SSRP-Amgen 和斯坦福医学院院长办公室两项资助均要求美国公民或永久居民身份，"
                "在美国、波多黎各或其他美国属地获认证的四年制院校就读，GPA 至少 3.2。"
                "另需核对年级和读博意向，MD/PhD 仅在特殊情况下考虑",
            )
        if field == "funding" and quote == c.funding_evidence:
            note = note or _limited_award(quote) or _award_selection(c, quote)
        if note:
            if not (url := _citation(c, field)):
                return None
            hits.add((*note, url))
    return hits.pop() if len(hits) == 1 else None
