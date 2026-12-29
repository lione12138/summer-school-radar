"""Evidence-backed applicant conditions shared by browsing and the application checklist."""
from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

from .application_access import access_flags
from .application_aid import aid_restriction
from .application_study import study_requirements
from .evidence import document_key
from .models import Candidate
from .site_evidence import _official_evidence, eligibility_source_url, verified_nomination_source
from .urls import safe_external_url


_ACCESS = {
    "worldwide": ("Applications welcome worldwide", "面向全球申请"),
    "nationality_priority": ("Preference by nationality or region", "部分国籍或地区的申请者优先"),
    "us_status": ("US citizenship or residency rules apply", "须符合美国公民或居留身份要求"),
    "us_enrolment": ("Enrolment at a US institution", "要求在美国院校就读"),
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


@dataclass(frozen=True)
class ApplicationConditions:
    access: tuple[str, ...] = ()
    study: tuple[str, str] | None = None
    aid: tuple[str, str, str] | None = None
    eligibility_url: str = ""

    @property
    def access_note(self) -> tuple[str, str] | None:
        if not self.access:
            return None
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
    return ApplicationConditions(access, study, aid, url)
