from datetime import date

import pytest

from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date


DAY = date(2026, 12, 27)
GRANT = (
    "A limited number of grants are available to support the attendance of selected participants, "
    "with priority given to participants from developing countries."
)
CALL = "The call for applications is open. Application deadline: 5 March 2027."


def school(offer, call=CALL, *, stale=False, as_of=DAY):
    source = Source("Institute", "https://institute.example.edu/calendar", "1", "Europe", "research_institute")
    title = "Summer School on Climate Dynamics"
    text = f"{title}. In-person, 12-23 July 2027. {call} {offer} There is no registration fee."
    page = Page(source.url + "/school", title, text, "", source, as_of, stale_if_error=stale)
    with evaluation_date(as_of):
        item = extract_candidate(page, {})
        assert item
        return apply_hard_filters(item, {})


def test_limited_attendance_grants_preserve_priority_without_promising_expenses():
    with evaluation_date(DAY):
        item = school(f"Grants: {GRANT}")
        assert item.deadline == date(2027, 3, 5)
        assert item.fee_eur == 0
        assert item.funding_available is True
        assert item.funding_evidence == item.funding_scope == GRANT
        terms = financial_terms(item)
        assert terms.support_status == "conditional"
        assert {terms.travel_support, terms.accommodation, terms.meals} == {"unknown"}
        assert public_tier(item) == "competitive"


def test_general_deadline_does_not_extend_financial_support():
    call = ("The deadline for applicants requesting financial and/or visa support is 15 December 2026; "
            "the deadline for all other applicants is 15 February 2027.")
    with evaluation_date(DAY):
        item = school(f"Grants: {GRANT}", call)
        assert item.deadline == date(2027, 2, 15)
        assert item.funding_available is None
        assert public_tier(item) == "low-fee"


@pytest.mark.parametrize("offer", [
    "A limited number of grants are available.",
    GRANT.replace("selected participants", "international speakers"),
    GRANT.replace("are available", "are not available"),
    f"Previous edition. Grants: {GRANT}",
    f"Summer 2026. Grants: {GRANT}",
    f"It is not true that {GRANT}",
    f"This offer is not valid this year. Grants: {GRANT}",
    f"Grants: {GRANT} Applications for support closed last week.",
    f"Grants: {GRANT} No financial aid is available this year.",
    f"Grants: {GRANT} Apply for support by 1 March 2027.",
    f"Grant deadline: 1 March 2027. Grants: {GRANT}",
    f"Grants: {GRANT} Deadline for financial assistance: 1 March 2027.",
    f"Grants: {GRANT} {GRANT}",
])
def test_ambiguous_grants_are_not_assigned_to_the_current_call(offer):
    assert school(offer).funding_available is None


def test_stale_or_closed_pages_cannot_add_an_attendance_grant():
    assert school(GRANT, stale=True).funding_available is None
    assert school(GRANT, as_of=date(2027, 3, 6)).funding_available is None
