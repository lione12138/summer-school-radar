from types import SimpleNamespace

import pytest

from research_school_radar.financial_normalization import financial_terms, recommendation_funding
from research_school_radar.linked_costs import cost_fields


def _record(evidence, scope=""):
    return SimpleNamespace(fee="EUR 650", fee_eur=650, funding_available=True,
                           funding_evidence=evidence, funding_scope=scope)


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
