from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.award_summary import award_summary
from research_school_radar.extract import sample_candidate
from research_school_radar.financial_normalization import financial_terms, residential_summary
from research_school_radar.localization import financial_summary_zh
from research_school_radar.record_audit import reviewed_facts
from research_school_radar.detail_content import edition_sections
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_components import financial_summary_short
from research_school_radar.site_detail import render_opportunity_detail
from research_school_radar.site_public_api import public_api_payload


STIPEND = "Interns will be given a stipend for the summer. Housing and travel expenses will be covered."
WAIVER = ("With generous funding from the Heising-Simons Foundation, all applicants selected to participate in "
          "AstroTech will be provided with a fee waiver and substantial financial assistance for travel and accommodations.")


@pytest.fixture
def school():
    with evaluation_date(date(2026, 12, 30)):
        yield replace(
            sample_candidate({}), title="AstroAI Summer Research Program", source_layer="1",
            start_date=date(2027, 6, 1), end_date=date(2027, 8, 6), duration_days=67,
            deadline_status="open", deadline=date(2027, 3, 1), fee="", fee_eur=None, fee_evidence="",
            funding_available=True, funding_type=["stipend"], funding_scope=STIPEND,
            funding_evidence=STIPEND, evidence_sources={}, evidence_excerpts={},
        )


def test_unspecified_stipend_with_explicit_housing_and_travel(school):
    before = financial_terms(school)
    record, = public_api_payload([school])["opportunities"]
    assert record["financial_summary"] == financial_summary_short(school) == (
        "Stipend amount unspecified · Housing and travel expenses covered"
    )
    assert record["financial_summary_zh"] == financial_summary_zh(school) == "津贴金额未说明 · 项目承担住宿及差旅费"
    assert financial_terms(school) == before and school.fee_eur is None


@pytest.fixture
def land_use(school):
    url = "https://act4cap27.eu/iiasa-summer-school-2027/"
    fee = "and practical information The course fee is fully covered by the ACT4CAP27 and BrightSpace projects"
    costs = ("participants are responsible for their own: Travel and transportation costs Accommodation "
             "Other dinners and personal expenses Visa application fees, where applicable. "
             "No scholarships are available to cover these additional costs. The training team will provide sugges")
    return replace(
        school, title="Applications open: IIASA ACT4CAP27-BrightSpace Summer School", type="summer school",
        identity_key="iiasa-act4cap-brightspace:2027", programme_key="iiasa-act4cap-brightspace",
        source_url=url, application_link=url, registry_id=url,
        deadline=date(2027, 1, 31), deadline_evidence="Applications are open until 31 January 2027",
        start_date=date(2027, 6, 7), end_date=date(2027, 6, 11), duration_days=5,
        fee=fee, fee_evidence=fee, funding_available=False, funding_type=[], funding_evidence=costs,
        funding_scope="", financial_access_status="unresolved",
        failed_recommendation_conditions=["funding is not explicit and fee equivalence is uncertain"],
        detail_sections=[dict(
            check="project_costs", heading="Personal expenses", heading_zh="个人开支",
            text="Course fee covered.\n\nPay for travel and accommodation.",
            text_zh="项目承担课程费。\n\n交通和住宿自理。", identity="iiasa-act4cap-brightspace:2027",
            source_url=url, portal=url, starts="2027-06-07", ends="2027-06-11", closes="2027-01-31",
            fee_quote=fee, costs_quote=costs + "tions and practical information to help participants organise their stay.",
        )],
        evidence_sources={"fee": url, "fee_evidence": url, "funding_evidence": url},
    )


def test_project_covers_only_the_course_fee_in_the_display_summary(land_use):
    stamp, terms = reviewed_facts(land_use), financial_terms(land_use)
    with evaluation_date(land_use.deadline):
        record, = public_api_payload([land_use])["opportunities"]
        detail = render_opportunity_detail(land_use)
    assert record["financial_summary"] == "Course fee covered by the projects · Travel and accommodation at your expense"
    assert record["financial_summary_zh"] == "项目承担课程费 · 差旅和住宿自理"
    assert record["financial_summary"] in detail and record["financial_summary_zh"] in detail
    assert record["directory_tier"] == "official-listing" and record["funding_tier"] == "unresolved"
    assert land_use.fee_eur is None and land_use.funding_available is False
    assert reviewed_facts(land_use) == stamp and financial_terms(land_use) == terms


def test_project_coverage_requires_both_complete_statements_from_the_current_call(land_use):
    row = land_use
    for changes in (
        dict(detail_sections=[]), dict(end_date=date(2027, 6, 12)),
        dict(identity_key="different:2027"), dict(programme_key="different"), dict(registry_id=""),
        dict(application_link=row.source_url + "apply"), dict(source_conflicts=["fee"]),
        dict(deadline=date(2027, 2, 1)), dict(start_date=date(2027, 6, 8)), dict(deadline_status="closed"),
        dict(fee_evidence=row.fee[:-1]), dict(fee_eur=250), dict(funding_available=True),
        dict(funding_evidence=row.funding_evidence.split(" No scholarships")[0]),
        dict(funding_evidence=row.funding_evidence.replace("Accommodation ", "")),
        dict(funding_evidence=row.funding_evidence + " other terms"),
        dict(evidence_excerpts={"fee": "Coverage is conditional."}),
        *(dict(evidence_sources={**row.evidence_sources, key: row.source_url + "other/"})
          for key in ("fee", "fee_evidence", "funding", "funding_evidence")),
    ):
        assert residential_summary(replace(row, **changes)) is None
    for key in ("fee_quote", "costs_quote", "source_url", "identity", "ends"):
        changed = replace(row, detail_sections=[{**row.detail_sections[0], key: "changed"}])
        assert not edition_sections(changed)
        assert residential_summary(changed) is None
    with evaluation_date(date(2027, 2, 1)):
        assert residential_summary(row) is None


def test_admitted_cohort_aid_has_no_promised_amount_or_full_reimbursement(school):
    row = replace(school, title="AstroTech Summer School", funding_type=["fee waiver"],
                  funding_scope="", funding_evidence=WAIVER)
    en, zh = award_summary(row)
    assert "All admitted applicants" in en and "housing and travel aid" in en and "covered" not in en
    assert "所有录取者均获费用减免及住宿和差旅补助" in zh and "金额未说明" in zh and "全额" not in zh
    assert not award_summary(replace(row, title="Other Summer School"))
    assert not award_summary(replace(row, funding_evidence=WAIVER.replace("all applicants", "some applicants")))


@pytest.mark.parametrize("changes", [
    {"fee": "300 EUR", "fee_eur": 300}, {"duration_days": 10}, {"funding_available": False},
    {"funding_scope": "Only available to a limited number of selected applicants."},
    {"source_conflicts": ["Contradictory funding terms"]},
    {"evidence_sources": {"funding": "https://another.example.edu/grant"}},
    {"evidence_excerpts": {"funding": "A stipend may be available."}},
    {"source_layer": "discovery", "discovery_verified": False},
    {"funding_scope": "", "funding_evidence": STIPEND.replace("will be covered", "may be covered")},
    {"funding_scope": "", "funding_evidence": STIPEND + " This offer applies to 2026 only."},
])
def test_incomplete_or_conflicting_evidence_cannot_expand_award(school, changes):
    assert award_summary(replace(school, **changes)) is None


def test_separate_meal_card_and_stipend_and_no_extra_grant_for_out_of_pocket_travel(school):
    row = replace(school, funding_scope="", funding_evidence=(
        "Participants will receive: A $6,300 stipend. Housing + $700 meal card at The University of Example."
    ))
    assert award_summary(row) == ("$6,300 stipend · Housing provided · $700 meal card", "津贴 $6,300 · 提供住宿 · 餐卡 $700")
    expenses = "Students will receive a fellowship stipend ($15k - $20k) to cover living expenses and travel."
    assert not award_summary(replace(row, funding_evidence=expenses))


def test_travel_limit_preserves_destination(school):
    row = replace(school, funding_scope="", funding_type=["accommodation support"], funding_evidence=(
        "They will be sponsored by ESA to cover accommodation and meals, as well as up to €350 for travelling to Belgium."
    ))
    assert award_summary(row) == ("Housing and meals covered · Up to €350 for travel to Belgium",
                                  "项目承担食宿费 · 前往 Belgium 的差旅补助最高 €350")


def test_weekly_stipend_keeps_conditions_and_separate_travel_cap(school):
    row = replace(school, funding_scope="", funding_evidence=(
        "Students accepted to the REU program will receive the following financial support: "
        "Travel cost support (upto $930). Stipend of $650/wk (with the final paycheck dispersed upon receipt "
        "of the final research paper). University of Example dormitory housing. Food allowance $175/wk."
    ))
    assert award_summary(row) == (
        "$650 per week · Final payment after submission of the research paper · University dormitory housing "
        "· Food allowance $175 per week · Travel up to $930",
        "每周 $650，提交研究论文后发放最后一笔款项 · 提供大学宿舍 · 每周餐补 $175 · 差旅补助最高 $930",
    )


def test_scholar_benefits_keep_audience_once(school):
    row = replace(school, funding_scope="", funding_evidence=(
        "Amgen Scholars’ benefits include a stipend, round-trip air travel to Beijing, paid summer session "
        "tuition, housing, and meal allowance on campus."
    ))
    en, zh = award_summary(row)
    assert en.count("Amgen Scholars") == zh.count("Amgen Scholars") == 1
    assert "Round-trip flights to Beijing" in en and "学费、住宿及校内餐补" in zh
