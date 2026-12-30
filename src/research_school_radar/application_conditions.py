"""Evidence-backed applicant conditions shared by browsing and the application checklist."""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from .application_access import access_flags
from .applicant_evidence import SCOPE, scope_origin
from .application_aid import aid_restriction
from .application_study import study_requirements
from .evidence import document_key
from .models import Candidate
from .site_evidence import _official_evidence, eligibility_source_url, verified_nomination_source
from .urls import safe_external_url


_ACCESS = {
    "worldwide": ("Applications welcome worldwide", "面向全球申请"),
    "international_invited": ("International undergraduate and graduate students are welcome",
                               "欢迎国际本科生和研究生申请"),
    "developing_country_priority": (
        "Mainly for students and faculty based in IMU-listed developing countries · "
        "A few places for students from other countries",
        "主要面向在 IMU 所列发展中国家学习或任教的学生和科研教师，其他国家的学生也有少量名额",
    ),
    "outside_japan_enrolment": ("Enrolment at a university outside Japan required", "须在日本以外的大学就读"),
    "alliance_priority": ("PhD students and postdocs · Priority for those affiliated with Circle U.",
                          "面向博士生和博士后，Circle U. 联盟成员院校申请者优先"),
    "member_country_audience": ("Applicants should come from or study in a country with a member society",
                                "申请者应来自指定学会成员所在国，或在该国就读"),
    "institutional_affiliation": ("Formal institutional affiliation required from application to programme end",
                                  "从申请到项目结束须保持正式的机构隶属关系"),
    "asia_pacific_audience": ("For applicants in Asia-Pacific · Check the regional criteria",
                              "面向亚太地区申请人，请核对地区范围"),
    "visiting_undergraduates": ("For undergraduates from other institutions", "面向外校本科生"),
    "us_study_routes": (
        "Undergraduates at US institutions, or US citizens, nationals or permanent residents studying abroad · "
        "Saudi students may qualify through NCA · Admitted student visa holders must apply for CPT or OPT before the start",
        "在美国院校读本科，或在美国境外读本科且为美国公民、国民或永久居民。沙特学生可另查 NCA 合作渠道。"
        "持学生签证的录取者须在项目开始前向所在院校申请 CPT 或 OPT",
    ),
    "us_status_or_study": ("US citizen, permanent resident or student at a US institution",
                           "须为美国公民、永久居民，或在美国院校就读"),
    "nationality_priority": ("Preference by nationality or region", "部分国籍或地区的申请者优先"),
    "us_status": ("US citizenship or residency rules apply", "须符合美国公民或居留身份要求"),
    "us_enrolment": ("Enrolment at a US institution", "要求在美国院校就读"),
    "us_limited": ("Most places require US citizenship or permanent residence · A few may consider international students",
                   "多数名额要求美国公民或永久居民身份，少量名额可考虑国际学生"),
    "us_exception": ("US citizenship or permanent residence normally required · One possible exception depends on funding",
                     "通常要求美国公民或永久居民身份，视经费可能另设 1 个例外名额"),
    "us_accreditation": ("No citizenship requirement · Enrolment at a US-accredited institution required",
                         "不限国籍，须在获美国认证的院校就读"),
    "us_citizenship_open": ("US citizenship is not required · Check other conditions", "不要求美国国籍，其他条件仍须核对"),
    "international_conditional": ("International students may apply · Check visa, travel and research security restrictions",
                                  "国际学生可申请，参加前须核对签证、出行和研究安全限制"),
    "us_work_authorization": ("Eligibility to work in the US is required · Check applicable visa options",
                              "须具备在美国工作的资格，请核对适用的签证安排"),
    "africa_audience": ("For early-career African researchers", "面向非洲青年科研人员"),
    "institution_audience": ("For first-year students at the named institution · Check the university",
                             "面向指定院校的一年级学生，请核对院校名称"),
    "europe_enrolment": ("Enrolment at a European institution", "要求在欧洲院校就读"),
    "asia_enrolment": ("Enrolment at an Asian institution", "要求在亚洲院校就读"),
    "asia_invited": ("Students at Asian universities are encouraged to apply", "欢迎在亚洲院校就读的学生申请"),
    "us_f1": ("International students studying in the US on an F-1 visa may apply", "在美国院校就读的 F-1 国际学生可申请"),
    "us_visa": ("Foreign nationals should check the visa and OPT or CPT requirements",
                "外籍申请人请核对签证类型及到岗前的 OPT 或 CPT 批准要求"),
    "enrolment_list": ("Check the list of eligible countries of study", "请核对就读国家名单"),
    "partner_institution": ("Check the list of participating institutions", "请核对参与院校名单"),
    "nomination": ("Nomination required", "须获得提名"),
    "non_chinese": ("Non-Chinese nationals", "面向非中国籍申请者"),
    "nationality_or_residence": ("Nationality or residency rules apply", "有国籍或居留身份要求"),
}


def same_host_source(candidate: Candidate, url: str) -> bool:
    if not safe_external_url(url):
        return False
    parts = urlsplit(url)
    return (parts.scheme == "https" and parts.username is None and parts.port in (None, 443)
            and parts.hostname == urlsplit(candidate.source_url).hostname)


def active_call(candidate: Candidate) -> bool:
    return bool(candidate.deadline_status == "open" and not candidate.is_past
                and safe_external_url(candidate.source_url)
                and (candidate.source_layer != "discovery" or candidate.discovery_verified))


def _work_note(quote: str) -> tuple[str, str] | None:
    """Separate self-arranged authorization from possible help for students abroad."""
    if re.search(r"\b(?:exceptions?|unless|formerly|previously|no longer)\b", quote, re.I):
        return None
    independent = re.search(
        r"\b[A-Z]{2,12} does not sponsor visas for individuals coming to do research as undergraduates, "
        r"so non-US citizens studying at non-US schools will need to secure their own visa and employment "
        r"authorization in order to participate\.", quote,
    )
    assisted = re.search(
        r"\bInternational students enrolled outside the U\.S\. may receive visa assistance "
        r"\(i\.e\., for eligible participants, [A-Z]{2,12} can sponsor a short-term J-1 visa\)\.", quote,
    )
    if independent and not assisted:
        return ("US work eligibility required · No visa sponsorship for undergraduate research",
                "须具备在美国工作的资格，主办方不为本科研究人员提供签证担保")
    if assisted and not independent:
        return ("US work eligibility required · Eligible students enrolled outside the US may receive short-term J-1 support",
                "须具备在美国工作的资格，在美国境外就读且符合条件的学生可能获得短期 J-1 签证协助")
    return None


@dataclass(frozen=True)
class ApplicationConditions:
    access: tuple[str, ...] = ()
    study: tuple[str, str] | None = None
    aid: tuple[str, str, str] | None = None
    eligibility_url: str = ""
    scope_url: str = ""
    study_url: str = ""
    work_note: tuple[str, str] | None = None

    @property
    def access_note(self) -> tuple[str, str] | None:
        if not self.access:
            return None
        if self.work_note:
            return self.work_note
        keys = sorted(self.access, key=lambda key: key == "nationality_priority")
        return " · ".join(_ACCESS[k][0] for k in keys), " · ".join(_ACCESS[k][1] for k in keys)

    @property
    def checks(self) -> list[str]:
        return [key for key, value in (("study", self.study), ("aid", self.aid)) if value]


def application_conditions(candidate: Candidate, evidence: dict | None = None) -> ApplicationConditions:
    if not active_call(candidate):
        return ApplicationConditions()
    aid = aid_restriction(candidate)
    url = eligibility_source_url(candidate)
    origin = candidate.evidence_sources.get("eligibility") or candidate.source_url
    same_host = same_host_source(candidate, url)
    if (not (same_host or verified_nomination_source(candidate, url))
            or document_key(origin) != document_key(url)):
        return ApplicationConditions(aid=aid)
    access = tuple(access_flags(candidate.eligibility))
    study = study_requirements(candidate.eligibility) if same_host else None
    if candidate.source_layer == "discovery":
        if evidence is None:
            evidence = _official_evidence(candidate)
        proof = evidence.get("eligibility") or {}
        if not proof.get("text") or document_key(proof.get("url", "")) != document_key(url):
            return ApplicationConditions(aid=aid)
        # Tracks may have separate extracts for the country list and study cutoff.
        # Compare the entire decision, so an unrelated quote cannot legitimise a summary.
        quotes = [proof["text"]]
        for number in range(2, len(candidate.evidence_excerpts) + 1):
            key = f"eligibility_{number}"
            if key not in candidate.evidence_excerpts:
                break
            if candidate.evidence_sources.get(key) != url:
                return ApplicationConditions(aid=aid)
            quotes.append(candidate.evidence_excerpts[key])
        text = " ".join(quotes)
        if access != tuple(access_flags(text)):
            access = ()
        if study and study != study_requirements(text):
            study = None
    extra = scope_origin(candidate) if not access else ""
    study_url = url
    work_note = None
    if extra:
        quote = candidate.evidence_excerpts[SCOPE]
        access = tuple(access_flags(quote))
        if access == ("us_work_authorization",):
            work_note = _work_note(quote)
        if not study and quote.startswith("Minimum qualifications:"):
            study = study_requirements(quote)
            study_url = extra
    return ApplicationConditions(access, study, aid, url, scope_url=extra, study_url=study_url, work_note=work_note)
