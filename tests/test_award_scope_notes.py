"""Selection for a named award must not become programme eligibility."""
from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.application_aid import aid_restriction
from research_school_radar.application_brief import application_checklist
from research_school_radar.extract import sample_candidate
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_filters import filter_values


HOME = "https://school.example.edu/course-2027"
ABSTRACT = (
    "Travel grants and registration fee waivers are available for participants. "
    "Selection of awardees is handled directly by the organizers. EMBO travel grants and registration fee waivers "
    "are allocated on the basis of the quality of the submitted abstract. Applicants do not need to apply "
    "separately for these but should indicate on the registration form if they wish to be considered."
)
RESIDENCE = (
    "There are no registration fees associated with the summer school. Refreshments and lunches during the workshop "
    "as well as accommodation (incl. breakfast) for four nights (June 15-19, 2027) for early-career participants "
    "will be covered by the LSC RECOMENT. Participants are asked to make their own travel arrangements "
    "and cover their travel costs to and from Trier University."
)
MERIT = (
    "This year again, IEHCA will offer several grants covering all or part of the registration fee. "
    "They will be awarded on the basis of scientific quality and the potential of the applications."
)
HARDSHIP = (
    "Participants, however, will be responsible for covering their travel expenses "
    "(in cases of hardship these can be covered by a limited number of scholarships)."
)
HOUSING = (
    "Funding to cover accommodation will be available, with particular attention to underrepresented groups "
    "and gender equality."
)


@pytest.fixture
def school():
    with evaluation_date(date(2026, 12, 30)):
        yield replace(
            sample_candidate({}), source_url=HOME, source_layer="1", registry_id=HOME,
            programme_key="course", eligibility="", start_date=date(2027, 6, 15),
            end_date=date(2027, 6, 18), duration_days=4, deadline=date(2027, 2, 1),
            deadline_status="open", duration_evidence="June 15–18, 2027", deadline_evidence="February 1, 2027",
            funding_evidence=ABSTRACT, funding_scope="", funding_available=True, fee="", fee_eur=None, fee_evidence="",
            evidence_sources=dict.fromkeys(("start_date", "end_date", "deadline", "funding_evidence",
                                            "funding_available", "funding_type"), HOME),
            evidence_excerpts={},
        )


@pytest.mark.parametrize(("quote", "en", "zh"), [
    (ABSTRACT, "registration fee waivers", "无需另行申请"),
    (MERIT, "full or partial", "学术质量"),
    (HARDSHIP, "hardship", "经济困难"),
    (HOUSING, "underrepresented groups", "性别平等"),
    (RESIDENCE, "Early-career", "4 晚"),
])
def test_only_the_named_award_is_conditioned(school, quote, en, zh):
    candidate = replace(school, funding_evidence=quote, funding_scope=quote)
    if quote == RESIDENCE:
        candidate = replace(candidate, fee_eur=0, fee="no registration fees")
    english, chinese, url = aid_restriction(candidate)
    assert en in english and zh in chinese and url == HOME
    assert "仅限" not in chinese
    assert filter_values(candidate)["access"] == "unconfirmed"
    assert "aid" in application_checklist(candidate).checks


@pytest.mark.parametrize("quote", [
    ABSTRACT.replace("should indicate", "need not indicate"),
    ABSTRACT.split("Applicants")[0].strip(), ABSTRACT + " Only for partner institutions.",
    RESIDENCE.replace("15-19", "15-20"), RESIDENCE.replace("2027", "2026"),
    "Previously: " + MERIT, HARDSHIP.replace("hardship", "illness"),
    HOUSING.replace("particular attention", "no particular attention"),
])
def test_do_not_publish_partial_changed_or_old_terms(school, quote):
    assert aid_restriction(replace(school, funding_evidence=quote, fee_eur=0)) is None


def test_do_not_extrapolate_a_checkout_after_the_last_day_of_the_month(school):
    invalid = RESIDENCE.replace("15-19", "27-31")
    row = replace(school, start_date=date(2027, 6, 27), end_date=date(2027, 6, 30),
                  funding_evidence=invalid, fee_eur=0)
    assert aid_restriction(row) is None
    assert aid_restriction(replace(school, funding_evidence=RESIDENCE, fee_eur=150)) is None


def test_award_terms_need_one_registered_edition(school):
    for other in (
        replace(school, source_layer="discovery", discovery_verified=True),
        replace(school, registry_id=""), replace(school, programme_key=""),
        replace(school, evidence_sources={}), replace(school, source_conflicts=["funding"]),
        replace(school, evidence_sources={**school.evidence_sources, "deadline": HOME + "/archived"}),
        replace(school, evidence_sources={**school.evidence_sources, "funding_evidence": HOME + "/others"}),
        replace(school, duration_days=5), replace(school, funding_scope="Previous edition"),
        replace(school, evidence_excerpts={"funding": "Separate award."}),
    ):
        assert aid_restriction(other) is None


def test_verified_discovery_needs_the_independent_bursary_quote(school):
    quote = ("Accommodation and meals will be provided, but delegates will have to cover the cost for their "
             "travel to Palma. ISCHE travel bursaries are available to students from low-GDP countries.")
    item = replace(school, source_layer="discovery", discovery_verified=True,
                   funding_evidence=quote, funding_scope=quote, evidence_sources={"organizer": HOME},
                   evidence_excerpts={"organizer": "Local organising committee"})
    assert aid_restriction(item) is None
    assert filter_values(item)["access"] == "unconfirmed"
    cited = replace(item, evidence_sources={"funding": HOME}, evidence_excerpts={"funding": quote})
    assert "低 GDP" in aid_restriction(cited)[1]
    assert filter_values(cited)["access"] == "unconfirmed"
