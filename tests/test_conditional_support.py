from datetime import date
from types import SimpleNamespace

import pytest

from research_school_radar.extract import sample_candidate
from research_school_radar.financial_normalization import financial_terms, recommendation_funding
from research_school_radar.linked_costs import cost_fields
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date


def _record(evidence, scope=""):
    return SimpleNamespace(fee="EUR 650", fee_eur=650, funding_available=True,
                           funding_evidence=evidence, funding_scope=scope)


_DISCRETIONARY_USE = (
    "Some laboratories may require commuting by train. "
    "The program will provide round-trip airfare for the most economical route. "
    "A stipend of JPY 120,000 will be provided and may be used at your discretion for meals and personal expenses."
)
_LIVING = "Scholars will receive a total stipend of € 1600 to cover living expenses."
_RECEIPTS = (
    "Non-local Scholars may claim up to € 350 as travel expenses for their travel to Berlin. "
    "To receive the reimbursement of travel expenses, students will need to provide original receipts "
    "and validated boarding passes."
)
_COLLEGE = "All Summer Scholars will be housed in a Lakes college, free of charge."
_TRAVEL = (
    "Scholars not normally resident in Lakes will be able to claim up to £240 towards the cost of travel "
    "from their home to Lakes. Receipts and reimbursement claim forms will need to be provided."
)
_LAB = (
    "The host research group covers the costs of housing for the whole period of the research stay "
    "and reimburses travel costs to Switzerland for the selected applicant."
)
_EXCLUSIONS = (
    "Local living expenses (such as meals and local transportation) are not covered by the host research group. "
    "Insurance costs are not reimbursed by the host research group."
)
_EXTERNAL_TRAVEL = "The travel grants are funded and administered exclusively by the organisations listed."


@pytest.mark.parametrize("quote", [
    _EXTERNAL_TRAVEL,
    "Travel Grants Organisations that offer travel grants: Association A (applications via this form ) "
    "Foundation B " + _EXTERNAL_TRAVEL,
])
def test_independently_administered_travel_grants_are_not_part_of_admission(quote):
    with evaluation_date(date(2026, 12, 29)):
        row = sample_candidate({})
        row.fee, row.fee_eur, row.fee_evidence = "free of charge", 0, "free of charge"
        row.funding_type, row.funding_evidence, row.funding_scope = ["travel grant"], quote, ""
        assert public_tier(row) == "competitive"
    terms = financial_terms(row)
    assert terms.support_status == terms.travel_support == "conditional"
    assert not recommendation_funding(row)
    assert row.funding_evidence == quote


@pytest.mark.parametrize("quote", [
    "Travel grants are funded by the organisations listed.",
    "All admitted participants receive a travel grant. " + _EXTERNAL_TRAVEL,
    _EXTERNAL_TRAVEL + " The grants are guaranteed to every student.",
])
def test_sponsorship_alone_does_not_restrict_a_travel_award(quote):
    terms = financial_terms(_record(quote))
    assert terms.support_status == terms.travel_support == "offered"


def test_nonresident_claim_is_limited_to_the_same_city_as_the_free_college_accommodation():
    terms = financial_terms(_record(_COLLEGE, _TRAVEL))
    assert terms.support_status == "offered" and terms.accommodation == "covered"
    assert terms.travel_support == "conditional" and terms.support_scope == _TRAVEL
    assert terms.meals == "unknown"
    for scope in (_TRAVEL.replace("Lakes", "York"), _TRAVEL.replace("£240", "£0"), _TRAVEL.partition(". ")[0]):
        assert financial_terms(_record(_COLLEGE, scope)).travel_support == "unknown"
    assert financial_terms(_record("Housing details follow.", _TRAVEL)).travel_support == "unknown"
    assert financial_terms(_record(_COLLEGE, _TRAVEL + " Only for selected students.")).support_status == "conditional"


@pytest.mark.parametrize("evidence, scope", [(_LAB, _EXCLUSIONS), (_LAB + " " + _EXCLUSIONS, "")])
def test_research_stay_reimburses_travel_to_destination_but_not_local_costs(evidence, scope):
    terms = financial_terms(_record(evidence, scope))
    assert terms.support_status == terms.travel_support == "offered"
    assert terms.accommodation == "covered" and terms.meals == "not_covered"
    assert financial_terms(_record("Last year " + _LAB)).accommodation != "covered"
    restricted = financial_terms(_record(_LAB, "A limited number of grants are available."))
    assert restricted.support_status == restricted.travel_support == restricted.accommodation == "conditional"


def test_choice_of_how_to_spend_confirmed_stipend_is_not_a_condition_of_receipt():
    record = _record(_DISCRETIONARY_USE, "Participants must arrange their own health insurance.")
    terms = financial_terms(record)
    assert terms.support_status == terms.travel_support == "offered"
    assert terms.meals == "unknown"
    assert record.funding_evidence == _DISCRETIONARY_USE


def test_conditional_reimbursement_does_not_downgrade_separate_living_stipend():
    terms = financial_terms(_record(_LIVING, _RECEIPTS))
    assert terms.support_status == "offered" and terms.travel_support == "conditional"
    assert terms.support_scope == _RECEIPTS
    assert terms.meals == terms.accommodation == "unknown"


@pytest.mark.parametrize(("evidence", "scope"), [
    (_DISCRETIONARY_USE.replace("will be provided", "may be provided"), ""),
    (_DISCRETIONARY_USE, "Only for students at partner universities."),
    (_DISCRETIONARY_USE, "Students may receive funding if selected."),
    ("A stipend may be used at your discretion for travel.", ""),
    ("Subject to availability. " + _LIVING, _RECEIPTS),
    (_LIVING, _RECEIPTS + " All support is conditional."),
    (_LIVING.replace("will receive", "may receive"), _RECEIPTS),
])
def test_separate_conditions_still_apply_to_stipend(evidence, scope):
    assert financial_terms(_record(evidence, scope)).support_status == "conditional"


@pytest.mark.parametrize("promise", [
    "Additionally, students receive free housing, travel to/from the REU site, and other benefits.",
    "Participants will receive a $5,000 stipend and University housing is provided.",
    "Housing and travel expenses will be covered.",
])
def test_housing_requires_a_positive_promise(promise):
    assert financial_terms(_record(promise)).accommodation == "covered"
    assert financial_terms(_record("Last year " + promise)).accommodation != "covered"
    assert financial_terms(_record("Housing information is available.")).accommodation == "unknown"


@pytest.mark.parametrize("evidence", [
    "Travel grants are available to assist: Students enrolled at AMSI Member Universities.",
    "Flight assistance is provided for students of AINSE affiliated universities.",
    "Indicate if you would also like to apply for the travel grant provided by EGU.",
    "Fee waivers are available for all participants from low-income countries.",
    "All participants based in Thailand receive a stipend.",
    "Some participants receive a scholarship.",
    "Two full scholarships are available.",
    "Six registration fee waivers are offered.",
    "Six travel grants are available.",
    "Travel grants are available only to UK residents.",
])
def test_restricted_awards_stay_conditional_even_with_optimistic_scope(evidence):
    row = _record(evidence, "All participants are supported.")
    assert financial_terms(row).support_status == "conditional"
    assert not recommendation_funding(row)


@pytest.mark.parametrize("evidence", [
    "Fee waivers are available for all participants from low-income countries.",
    "All participants based in Thailand receive a stipend.",
    "Some participants receive a scholarship.",
    "Six registration fee waivers are offered.",
    "All students at partner institutions receive a travel grant.",
    "Six travel grants are available.",
])
def test_linked_award_preserves_verbatim_restriction_and_does_not_change_the_ticket(evidence):
    fields = cost_fields(evidence, "funding", {})
    assert fields["funding_evidence"] == evidence
    assert not any(key.startswith("fee") for key in fields)
    row = SimpleNamespace(fee="EUR 650", fee_eur=650, **fields)
    assert financial_terms(row).support_status == "conditional"
    assert not recommendation_funding(row)


def test_award_limit_still_applies_to_benefits_in_the_next_sentence():
    row = _record("Two full scholarships are available. Accommodation and meals are covered. "
                  "Travel support is subject to availability.")
    terms = financial_terms(row)
    assert terms.support_status == terms.travel_support == "conditional"
    assert terms.accommodation == terms.meals == "conditional"


@pytest.mark.parametrize("travel", [
    "Students may apply for one of two travel grants.",
    "Travel grants are available to students from low-income countries.",
])
def test_all_admitted_students_keep_guaranteed_board_with_separate_competitive_travel(travel):
    row = _record("Accommodation and meals are covered for all admitted students. " + travel)
    terms = financial_terms(row)
    assert terms.support_status == "offered"
    assert terms.accommodation == terms.meals == "covered"
    assert terms.travel_support == "conditional"


def test_paid_by_others_is_not_housing_support():
    row = _record("A small access fund is available only to eligible UK-based participants; "
                  "other attendees cover travel and accommodation.")
    terms = financial_terms(row)
    assert terms.support_status == "conditional"
    assert terms.travel_support == terms.accommodation == "not_covered"


def test_separate_conditional_waiver_survives_explicit_travel_and_housing_costs():
    text = "Competitive fee waivers are available. Participants must cover their travel and accommodation."
    fields = cost_fields(text, "funding", {})
    assert fields["funding_evidence"] == text and fields["funding_type"] == ["fee waiver"]
    row = SimpleNamespace(fee="EUR 650", fee_eur=650, **fields)
    terms = financial_terms(row)
    assert terms.support_status == "conditional"
    assert terms.travel_support == terms.accommodation == "not_covered"
    assert terms.fee_eur == 650 and not recommendation_funding(row)


def test_denied_fee_waiver_cannot_resolve_a_conflicting_funding_claim():
    row = _record("No fee waivers are available. Participants must cover their travel and accommodation.",
                  "Limited fee waivers")
    assert financial_terms(row).support_status == "conflicting"


def test_eligibility_in_a_link_alone_is_not_a_conditional_offer():
    row = _record("See our support page for students at member universities.")
    assert financial_terms(row).support_status == "unknown"


@pytest.mark.parametrize("text", [
    "Registration is free. This offer is restricted to students at partner institutions.",
    "Registration is free. Eligibility restrictions apply.",
])
def test_separate_fee_restriction_cannot_set_a_general_registration_price(text):
    assert cost_fields(text, "fees", {}) == {}
