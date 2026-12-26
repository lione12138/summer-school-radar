from types import SimpleNamespace

import pytest

from research_school_radar.financial_evidence import SELF_PAID_TRAVEL, benefit_facts, benefit_status
from research_school_radar.financial_normalization import financial_terms


DORM = "Costs of dorm accommodations will be reimbursed by QRI, contingent upon attendance."
TRAVEL = "Students for the Summer School are expected to cover the cost of travel."


def terms(quote, scope):
    return financial_terms(SimpleNamespace(
        funding_available=True, funding_evidence=quote, funding_scope=scope, fee="", fee_eur=0.0,
    ))


@pytest.mark.parametrize("quote", [DORM, DORM + " " + TRAVEL])
def test_school_housing_does_not_imply_travel_support(quote):
    record = terms(quote, DORM + " " + TRAVEL)
    assert record.accommodation == "covered"
    assert record.travel_support == "not_covered"
    assert record.support_status == "offered"


@pytest.mark.parametrize("quote", [
    "Grants for students are expected to cover the cost of travel.",
    "Grants for participants cover travel.",
    "The institute will cover the cost of travel.",
])
def test_students_are_not_the_payer_of_an_organizer_grant(quote):
    assert not SELF_PAID_TRAVEL.search(quote)
    assert benefit_status(benefit_facts(quote), "travel") == "covered"


def test_scope_cannot_create_a_travel_grant_or_hide_a_contradiction():
    assert terms(DORM, "All travel will be covered.").travel_support == "unknown"
    assert terms("All travel will be covered.", TRAVEL).travel_support == "conflicting"
    assert terms("Travel grants are available to selected participants.", TRAVEL).travel_support == "conditional"
