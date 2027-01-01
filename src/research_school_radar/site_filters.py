from __future__ import annotations

from collections import Counter

from .application_brief import ApplicationChecklist, application_checklist
from .application_conditions import ApplicationConditions, application_conditions
from .audience_facets import LEVELS, audience_levels
from .browse_topics import candidate_topics, canonical_topics
from .localization import topic_zh
from .models import Candidate
from .site_assets import render_template
from .venue_facets import COUNTRIES, venue_facets


# Keep these values stable when the last matching edition closes. Otherwise
# a saved query would silently turn into an unfiltered directory.
# Include explicit invitations and specific routes for international applicants.
# A work permit requirement or a possible funding exception alone is insufficient.
INTERNATIONAL_ROUTES = (
    "worldwide", "international_invited", "international_conditional", "us_f1", "us_visa",
    "outside_japan_residence", "international_no_visa_docs", "outside_europe_invited",
    "us_limited", "us_accreditation", "us_citizenship_open", "us_study_routes", "us_study_or_work",
)
ACCESS_GROUPS = (
    ("Application scope", "申请范围概览", ("international", "worldwide", "international_invited",
                                        "international_conditional", "international_no_visa_docs", "unconfirmed")),
    ("Region or country of study", "所在地区与就读地", (
        "asia_enrolment", "asia_invited", "asia_pacific_audience", "outside_japan_enrolment", "europe_enrolment",
        "outside_europe_invited", "us_enrolment", "us_study_or_work", "university_exclusion", "africa_audience", "developing_country_priority", "enrolment_list", "member_country_audience",
    )),
    ("University or affiliation", "院校与机构", (
        "partner_institution", "institution_audience", "institutional_affiliation", "alliance_priority",
        "us_accreditation", "nomination", "visiting_undergraduates", "medical_school_invitation", "ecsr_priority",
    )),
    ("Citizenship, residence or visa", "国籍、居留与签证", (
        "non_chinese", "nationality_or_residence", "nationality_priority", "us_status", "us_status_or_study",
        "us_study_routes", "us_ab540", "outside_japan_residence",
        "us_limited", "us_exception", "us_citizenship_open", "us_f1", "us_visa", "us_work_authorization",
        "uk_work_authorization",
    )),
)
ACCESS_LABELS = {
    "international": ("International applicants", "国际生申请机会"),
    "international_invited": ("International students invited", "欢迎国际本科生和研究生"),
    "outside_europe_invited": ("Outside Europe welcome", "欢迎欧洲以外的申请者"),
    "outside_japan_residence": ("Must live outside Japan", "须居住在日本境外"),
    "international_no_visa_docs": ("International without visa letters", "欢迎国际生，不提供签证材料"),
    "ecsr_priority": ("ECSR institutions first", "ECSR 成员院校优先"),
    "medical_school_invitation": ("Medical school invitation", "鼓励本校医学生申请"),
    "us_ab540": ("US status or AB 540", "美国身份或符合 AB 540 条件"),
    "outside_japan_enrolment": ("Study outside Japan", "须在日本以外就读"),
    "asia_pacific_audience": ("Asia-Pacific applicants", "面向亚太地区"),
    "member_country_audience": ("Member society countries", "学会成员所在国"),
    "developing_country_priority": ("IMU developing countries first", "IMU 所列发展中国家优先"),
    "institutional_affiliation": ("Affiliation required", "须保持机构隶属关系"),
    "alliance_priority": ("Alliance members first", "联盟成员院校优先"),
    "visiting_undergraduates": ("Undergraduates from other institutions", "面向外校本科生"),
    "us_study_routes": ("US study, US status or NCA route", "在美就读、美国身份或 NCA 渠道"),
    "us_status_or_study": ("US status or US study", "美国身份或在美就读"),
    "worldwide": ("Worldwide", "面向全球申请"),
    "asia_enrolment": ("Study in Asia required", "须在亚洲院校就读"),
    "asia_invited": ("Asia students invited", "欢迎亚洲院校在读生"),
    "europe_enrolment": ("Study in Europe required", "须在欧洲院校就读"),
    "university_exclusion": ("Excluded university locations", "部分就读地受限"),
    "us_study_or_work": ("Study or work in the US", "在美国学习或工作"),
    "us_enrolment": ("US study required", "须在美国院校就读"),
    "us_f1": ("US F-1 student route", "在美 F-1 学生可申请"),
    "us_visa": ("US visa conditions", "美国签证条件"),
    "us_status": ("US status required", "美国公民或居留要求"),
    "us_limited": ("Limited international places", "少量名额考虑国际学生"),
    "us_exception": ("Possible US status exception", "美国身份要求或有例外"),
    "us_accreditation": ("US accreditation required", "须在获美国认证的院校就读"),
    "us_citizenship_open": ("US citizenship not required", "不要求美国国籍"),
    "international_conditional": ("International with conditions", "国际学生有条件申请"),
    "uk_work_authorization": ("UK work eligibility", "英国工作资格要求"),
    "us_work_authorization": ("US work eligibility", "美国工作资格要求"),
    "africa_audience": ("African researchers", "非洲青年科研人员"),
    "institution_audience": ("First year at named institution", "指定院校一年级学生"),
    "non_chinese": ("Non-Chinese nationals", "面向非中国籍申请者"),
    "nationality_or_residence": ("Other citizenship rules", "其他国籍或居留要求"),
    "enrolment_list": ("Countries of study", "限定就读国家名单"),
    "partner_institution": ("Institution list", "参与院校名单"),
    "nomination": ("Nomination required", "须获得提名"),
    "nationality_priority": ("Geographic preference", "国籍或地区优先"),
    "unconfirmed": ("Scope unconfirmed", "申请范围待核实"),
}
CONDITION_LABELS = {
    "study": ("Age or enrolment", "年龄或学籍条件"),
    "aid": ("Funding eligibility", "资助资格条件"),
    "documents": ("Forms and documents", "申请材料与表格"),
    "references": ("Referee details or letters", "推荐人或推荐信"),
    "english": ("English language information", "英语说明"),
}
SUPPORT_LABELS = {
    "salary": ("Salary or stipend", "薪资或津贴"),
    "lodging": ("Accommodation", "住宿支持"),
    "meals": ("Meals", "餐食支持"),
    "travel": ("Travel support", "差旅支持"),
    "waiver": ("Registration grant or waiver", "注册费补助或减免"),
}


def support_types(candidate: Candidate) -> list[str]:
    return application_checklist(candidate).benefits


def filter_values(
    candidate: Candidate, conditions: ApplicationConditions | None = None, checklist: ApplicationChecklist | None = None,
) -> dict[str, str]:
    conditions = conditions or application_conditions(candidate)
    checklist = checklist or application_checklist(candidate, conditions=conditions)
    return {
        "access": "|".join(conditions.access) or "unconfirmed",
        "condition": "|".join(checklist.checks),
        "country": "|".join(venue_facets(candidate).countries), "level": "|".join(audience_levels(candidate)),
        "month": candidate.deadline.strftime("%Y-%m") if candidate.deadline else "",
        "benefit": "|".join(checklist.benefits),
    }


def render_filters(candidates: list[Candidate]) -> str:
    by_candidate = [candidate_topics(c) for c in candidates]
    topics = sorted(canonical_topics([t for tags in by_candidate for t in tags]), key=str.casefold)
    topic_options = [{"value": topic.lower(), "en": topic, "zh": topic_zh(topic)} for topic in topics]
    if any(not tags for tags in by_candidate):
        topic_options.append({"value": "unknown", "en": "Not confirmed", "zh": "暂未核实"})
    values = [filter_values(c) for c in candidates]
    scopes = [row["access"].split("|") for row in values]
    counts = Counter(key for scope in scopes for key in scope)
    counts["international"] = sum(not set(scope).isdisjoint(INTERNATIONAL_ROUTES) for scope in scopes)
    totals = {name: Counter(key for row in values for key in row[name].split("|") if key)
              for name in ("condition", "benefit")}
    options = []
    for name, en, zh, labels in [
        ("country", "Country or region", "国家或地区", {key: (key, zh) for key, zh in COUNTRIES.items()}),
        ("level", "Study or career stage", "适用学段或职业阶段", LEVELS),
        ("month", "Deadline month", "截止月份", {}),
        ("benefit", "Support type", "资助范围", SUPPORT_LABELS),
    ]:
        present = {v for row in values for v in row[name].split("|") if v}
        choices = [(v, *labels.get(v, (v, v))) for v in sorted(present)]
        if name in {"country", "level"} and any(not row[name] for row in values):
            choices.append(("unknown", "Not confirmed", "暂未核实"))
        options.append((name, en, zh, choices))
    return render_template(
        "components/filters.html", topics=topic_options, options=options,
        access_labels=ACCESS_LABELS, condition_labels=CONDITION_LABELS,
        access_groups=ACCESS_GROUPS, access_counts=counts, international_routes=INTERNATIONAL_ROUTES, totals=totals,
    )


def render_pagination() -> str:
    return render_template("components/pagination.html")
