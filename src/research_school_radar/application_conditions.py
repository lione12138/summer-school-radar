"""Evidence-backed applicant conditions shared by browsing and the application checklist."""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from .application_access import access_flags
from .applicant_evidence import SCOPE, scope_origin
from .application_aid import aid_restriction
from .application_routes import MEDICAL_INVITATION
from .application_study import study_requirements
from .detail_content import SCOPE_CHECKS, edition_sections, reviewed_notes
from .evidence import document_key
from .models import Candidate
from .site_evidence import _official_evidence, eligibility_source_url, verified_nomination_source
from .track_scope import validated_track_scope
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
    "outside_europe_invited": (
        "Mainly doctoral and research students from or studying in EERA member countries · "
        "Applicants outside Europe also welcome",
        "主要面向来自 EERA 成员国或在当地就读的博士生和研究型学生，也欢迎欧洲以外的申请者",
    ),
    "outside_japan_residence": (
        "All nationalities welcome · You must live outside Japan when you apply",
        "不限国籍，申请时须居住在日本境外",
    ),
    "international_no_visa_docs": (
        "International applicants welcome · No invitation letters or visa documents provided",
        "欢迎国际申请者，主办方不提供邀请函或签证支持文件",
    ),
    "ecsr_priority": ("Priority for PhD students at ECSR member institutions", "ECSR 成员院校的博士生优先录取"),
    "medical_school_invitation": ("The named medical school encourages its own students to apply",
                                  "项目鼓励指定医学院的在读学生申请"),
    "us_ab540": ("US citizens, permanent residents or AB 540 eligible students",
                 "美国公民、永久居民或符合 AB 540 条件的学生"),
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
    "uk_work_authorization": ("Proof of the right to work in the UK is required", "须提供在英国合法工作的资格证明"),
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


def _department_status(candidate: Candidate, url: str) -> tuple[str, str] | None:
    """An NSF portal and the department can list different US status categories."""
    if (candidate.source_layer != "1" or candidate.sessions or candidate.source_conflicts
            or not candidate.start_date or candidate.registry_id != candidate.source_url
            or candidate.evidence_sources.get("eligibility") != url or url != candidate.source_url
            or not (candidate.application_link or "").startswith("https://etap.nsf.gov/award/")
            or candidate.eligibility != (
                "The department lists US citizenship or permanent residence and undergraduate enrolment. "
                "Check the NSF application criteria below if you are a US national.")):
        return None
    quote = candidate.evidence_excerpts.get("eligibility", "")
    end = re.fullmatch(
        r"To be eligible you must Be a US citizen or a permanent resident \(Note: We will not be able to accept "
        r"international students even if they pay for their housing\.\) Be an undergraduate student prior to "
        r"the program start Not graduate by ([A-Z][a-z]+) (20\d\d)", quote,
    )
    if not end or str(candidate.start_date.year) != end[2]:
        return None
    portal = [section["text"] for section in edition_sections(candidate)
              if section["source_url"] == candidate.application_link]
    if len(portal) != 1 or not portal[0].startswith(
        "NSF ETAP lists US citizens, US nationals and permanent residents. "
    ) or f"must not graduate before {end[1]} {end[2]}." not in portal[0]:
        return None
    return ("The department lists US citizens and permanent residents and excludes international students · "
            "NSF ETAP also lists US nationals. Confirm with the department if this applies to you",
            "院系限美国公民或永久居民，不接受国际学生。NSF ETAP 另列美国国民，非公民国民请向院系确认")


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
    access_detail: tuple[str, str] | None = None

    @property
    def access_note(self) -> tuple[str, str] | None:
        if not self.access:
            return None
        if self.access_detail:
            return self.access_detail
        keys = sorted(self.access, key=lambda key: key == "nationality_priority")
        return " · ".join(_ACCESS[k][0] for k in keys), " · ".join(_ACCESS[k][1] for k in keys)


def application_conditions(candidate: Candidate, evidence: dict | None = None) -> ApplicationConditions:
    if not active_call(candidate):
        return ApplicationConditions()
    aid = aid_restriction(candidate)
    url = eligibility_source_url(candidate)
    origin = candidate.evidence_sources.get("eligibility") or candidate.source_url
    same_host = same_host_source(candidate, url)
    verified_nomination = not same_host and verified_nomination_source(candidate, url)
    if (not (same_host or verified_nomination)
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
        if (not access and (route := evidence.get("track_scope")) and route.get("url") == url
                and route.get("text") == candidate.evidence_excerpts.get("track_scope")
                and validated_track_scope(candidate) == url):
            return ApplicationConditions(("worldwide",), study, aid, url, scope_url=url, study_url=url,
                                         access_detail=("This track has no country restriction",
                                                        "此申请渠道不限国家或地区"))
    extra = scope_origin(candidate) if not access else ""
    study_url = url
    access_detail = None
    if (verified_nomination and not candidate.sessions and not candidate.source_conflicts
            and candidate.eligibility == (
                "Graduate students from SLMath Academic Sponsoring Institutions or from the Department "
                "of Mathematics of any U.S. institution are eligible to be nominated. " + candidate.deadline_evidence
            )):
        access_detail = (
            "Graduate students at SLMath academic sponsors or in a US mathematics department "
            "need a nomination from their Director of Graduate Studies",
            "SLMath 学术赞助机构的研究生，或美国院校数学系的研究生，须由所在院系的研究生培养负责人提名",
        )
    if access == ("medical_school_invitation",) and (match := MEDICAL_INVITATION.fullmatch(candidate.eligibility)):
        access_detail = (f"The {match[1]} School of Medicine encourages its own students to apply",
                         f"项目鼓励 {match[1]} 医学院的在读学生申请")
    if access == ("us_enrolment", "us_status") and candidate.source_layer == "1":
        criteria, _, audience = candidate.eligibility.partition("\n\n")
        status, _, enrolment = criteria.partition("; ")
        if (criteria == candidate.evidence_excerpts.get("eligibility")
                and re.fullmatch(r"Be citizens or permanent residents of (?:the )?(?:United States|US)", status)
                and re.match(r"Be enrolled full[- ]time at an accredited four[- ]year "
                             r"(?:higher education institution|college|university)(?:;|, with preference)", enrolment)
                and re.search(r"undergraduate students [^.]{1,75}in the United States and "
                              r"(?:the United States|its) territories\.$", audience)):
            access_detail = ("US citizens or permanent residents · Full-time undergraduates at accredited four-year "
                             "institutions in the US or its territories",
                             "须为美国公民或永久居民，并在美国或其属地经认证的四年制院校全日制就读本科")
    if not access and not extra and (access_detail := _department_status(candidate, url)):
        access = ("us_status",)
    if extra:
        quote = candidate.evidence_excerpts[SCOPE]
        access = tuple(access_flags(quote))
        if access == ("us_work_authorization",):
            access_detail = _work_note(quote)
        if not study and quote.startswith("Minimum qualifications:"):
            study = study_requirements(quote)
            study_url = extra
    if not access and not extra and candidate.detail_sections:
        reviewed = reviewed_notes(candidate)
        for key in SCOPE_CHECKS:
            if key in reviewed:
                en, zh, extra = reviewed[key]
                access, access_detail = (key,), (en, zh)
                break
    return ApplicationConditions(access, study, aid, url, scope_url=extra, study_url=study_url, access_detail=access_detail)
