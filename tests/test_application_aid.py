from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.application_access import access_flags
from research_school_radar.application_aid import aid_restriction
from research_school_radar.extract import sample_candidate
from research_school_radar.run_date import evaluation_date
from research_school_radar.stipend_terms import NSF_AUDIENCE


HOME = "https://school.example.edu/summer"
AID = HOME + "/funding"
NSF = "NSF-funded applicants must be U.S. citizens or permanent residents ."
PARTNER = "Only students from partner universities are eligible for funding."
IMU = "Only participants from developing countries (as defined by the IMU classification ) are eligible for funding."
TRAVEL = (
    "Northwestern University will pay for lodging, instruction, and course materials. "
    "A limited amount of travel support is available for special situations where a participant is accepted "
    "but lacks funding or for participants from school districts and state government."
)
SCHOLARSHIP = (
    "scholarship funding is available to people who might otherwise be unable to attend the SRI. "
    "Scholarship awards will be made available to help with registration and travel costs. "
    "Applicants may apply to be considered for one or both."
)
GRANTS = (
    "A limited number of grants are available to support the attendance of selected participants, "
    "with priority given to participants from developing countries."
)


@pytest.fixture
def school():
    with evaluation_date(date(2026, 12, 29)):
        return replace(sample_candidate({}), source_url=HOME, source_layer="1", programme_key="research-school",
                       registry_id=HOME, eligibility="Open to students worldwide.", funding_available=True,
                       funding_evidence=IMU, funding_scope="", evidence_sources={"funding": AID}, evidence_excerpts={})


def test_funding_is_separate_from_worldwide_admission(school):
    en, zh, url = aid_restriction(school)
    assert "IMU" in en and "资助仅限" in zh and url == AID
    assert access_flags(school.eligibility) == ["worldwide"]
    text = school.eligibility + " " + PARTNER
    item = replace(school, eligibility=text, funding_evidence="Funding available.",
                   evidence_sources={"eligibility": AID}, evidence_excerpts={"eligibility": text})
    assert access_flags(text) == ["worldwide"]
    assert aid_restriction(item) == ("Funding restricted to partner institution students", "资助仅限合作院校学生", AID)


def test_registered_funding_sentence_needs_direct_field_provenance(school):
    item = replace(school, eligibility=NSF, evidence_sources={"eligibility": HOME}, funding_evidence="Stipend provided.")
    assert access_flags(item.eligibility) == []
    assert aid_restriction(item) == (
        "NSF funding restricted to US citizens or permanent residents", "NSF 资助仅限美国公民或永久居民", HOME,
    )
    assert aid_restriction(replace(item, registry_id="")) is None
    assert aid_restriction(replace(item, evidence_sources={})) is None
    assert aid_restriction(replace(item, evidence_sources={"eligibility": AID})) is None
    assert aid_restriction(replace(item, eligibility=NSF + " Others may also receive funding.")) is None


def test_nationals_are_preserved_only_when_explicitly_eligible(school):
    item = replace(school, funding_scope=NSF_AUDIENCE, funding_evidence="A stipend is available.",
                   eligibility="Enrolment required. " + NSF_AUDIENCE + " No minimum GPA to apply.",
                   evidence_sources={"funding_scope": HOME, "eligibility": HOME},
                   evidence_excerpts={"funding_scope": NSF_AUDIENCE})
    en, zh, url = aid_restriction(item)
    assert "US national" in en and "美国国民" in zh and url == HOME
    assert aid_restriction(replace(item, evidence_excerpts={})) is None
    assert aid_restriction(replace(item, eligibility="Last year. " + item.eligibility)) is None
    assert aid_restriction(replace(item, evidence_sources={"funding_scope": HOME, "eligibility": AID})) is None


@pytest.mark.parametrize("quote, english, chinese", [
    ("Travel grants are open only to students from partner universities.", "Travel grants", "差旅补助仅限"),
    ("Scholarships are restricted to students enrolled at a U.S. university.", "enrolled", "在美国高校就读"),
    ("Stipends are restricted to US permanent residents.", "residents", "津贴仅限美国永久居民"),
    ("Who can receive DAAD funding? Only students from the project's partner universities . "
     "The DAAD covers travel and stay (accommodation) for about 20–25 students; meals are not covered.",
     "Award not guaranteed", "差旅及住宿资助"),
    ("Tuition and registration fees are waived for students from ExampleTech partner institutions "
     "and institutions by invitation.", "invited", "受邀院校"),
    ("ISCHE travel bursaries are available to students from low-GDP countries.", "may qualify", "低 GDP"),
])
def test_names_the_award_and_the_applicable_condition(school, quote, english, chinese):
    en, zh, url = aid_restriction(replace(school, funding_evidence=quote))
    assert english in en and chinese in zh and url == AID


@pytest.mark.parametrize("quote, english, chinese", [
    (TRAVEL, "without funding or participants from school districts and state government", "或来自学区、州政府"),
    (SCHOLARSHIP, "may request a scholarship for registration, travel or both", "也可同时申请两项"),
    (GRANTS, "Priority for participants from developing countries", "来自发展中国家的参与者优先"),
])
def test_limited_awards_preserve_preferences_and_alternative_routes(school, quote, english, chinese):
    item = replace(school, funding_evidence=quote, funding_scope=quote)
    en, zh, url = aid_restriction(item)
    assert english in en and chinese in zh and url == AID
    assert "restricted" not in en and "仅限" not in zh
    assert access_flags(item.eligibility) == ["worldwide"]
    assert aid_restriction(replace(item, evidence_excerpts={"funding": quote + " With exceptions."})) is None
    assert aid_restriction(replace(item, evidence_sources={"funding": AID, "funding_scope": HOME})) is None


def test_award_preferences_require_the_full_award_quote(school):
    item = replace(school, funding_evidence="Limited grants available.", funding_scope=GRANTS,
                   eligibility=GRANTS + " Other terms may apply.",
                   evidence_sources={"funding_scope": HOME, "eligibility": HOME},
                   evidence_excerpts={"funding_scope": GRANTS})
    assert aid_restriction(item) is None
    assert aid_restriction(replace(school, funding_evidence=GRANTS, source_layer="discovery",
                                   discovery_verified=True, evidence_excerpts={"organizer": "University"})) is None


@pytest.mark.parametrize("quote", [
    "Applicants must be US citizens.", "No US citizenship required.",
    "Applicants from developing countries receive priority for funding.",
    "Awards are not limited to US citizens.", "Travel is reimbursed within the United States.",
    "Travel grants are open only to students from partner universities or by invitation.",
    "A US citizen or permanent resident. Contingent on funding other students may apply.",
    "Last year, " + NSF, NSF + " Except for students at EU universities.",
    "Stipends are restricted to US citizens or international students.",
    "Tuition and registration fees are waived for students from non-partner institutions.",
    "Due to NSF funding requirements, our program is open only to U.S. citizens or permanent residents.",
    "On-campus housing provided, $7,000 stipend for ten weeks of REU",
    "Participants receive: A $7,000 stipend for the 10-week program.",
    "primary funding sources are limited to U.S. citizens and permanent residents.",
    TRAVEL.split(" or for participants")[0] + ".", SCHOLARSHIP.replace("one or both", "only one"),
    GRANTS + " Only domestic applicants are eligible.", "Last year: " + GRANTS,
    GRANTS.replace("priority given", "admission priority given"),
])
def test_no_inference_from_admission_priorities_routes_or_exceptions(school, quote):
    assert aid_restriction(replace(school, funding_evidence=quote)) is None


@pytest.mark.parametrize("url", [
    "http://school.example.edu/aid", "https://school.example.edu.invalid/aid", "https://example.edu/aid",
    "https://user@school.example.edu/aid", "https://school.example.edu:444/aid", "javascript:alert(1)",
])
def test_rejects_unsafe_or_external_sources(school, url):
    assert aid_restriction(replace(school, evidence_sources={"funding": url})) is None
    assert aid_restriction(replace(school, evidence_sources={"funding": url, "funding_evidence": AID})) is None


def test_conflicting_or_unaudited_evidence_is_not_a_restriction(school):
    assert aid_restriction(replace(school, funding_available=False)) is None
    assert aid_restriction(replace(school, source_conflicts=["inconsistent awards"])) is None
    assert aid_restriction(replace(school, funding_scope="No nationality restrictions.")) is None
    assert aid_restriction(replace(school, evidence_excerpts={"funding": PARTNER})) is None
    assert aid_restriction(replace(school, eligibility=NSF, evidence_excerpts={"eligibility": NSF})) is None
    assert aid_restriction(replace(school, source_layer="discovery", discovery_verified=False)) is None
    verified = replace(school, source_layer="discovery", discovery_verified=True, evidence_excerpts={"funding": IMU})
    assert aid_restriction(verified)[2] == AID
    assert aid_restriction(replace(verified, evidence_sources={})) is None
    assert aid_restriction(replace(verified, evidence_excerpts={"organizer": "University"})) is None
    assert aid_restriction(replace(verified, evidence_excerpts={}, eligibility=PARTNER)) is None
    eligible = replace(verified, eligibility=PARTNER, evidence_excerpts={"eligibility": PARTNER},
                       evidence_sources={"eligibility": AID})
    assert aid_restriction(eligible)[1] == "资助仅限合作院校学生"
