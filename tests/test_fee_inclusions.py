from datetime import date

import pytest

from research_school_radar.extract import extract_candidate
from research_school_radar.financial_evidence import benefit_facts, benefit_status
from research_school_radar.financial_normalization import financial_terms, recommendation_funding
from research_school_radar.models import Page, Source


TODAY = date(2026, 12, 26)
INCLUSIONS = "This fee covers accommodation, meals, lecture fees, and all costs associated with field trips."


def _candidate(terms):
    source = Source("Institute", "https://school.example.edu/summer-school", "discovery", "global", "listing")
    text = (
        "Ocean Science Summer School 2027. In-person training. Dates: 1 July 2027 to 12 July 2027. "
        "Apply by 15 January 2027. Participants will be required to pay a registration fee of USD $800 . "
        + terms
    )
    page = Page(source=source, url=source.url, title="Ocean Science Summer School 2027",
                text=text, html="", fetched_at=TODAY)
    return extract_candidate(page, {}, as_of=TODAY)


@pytest.mark.parametrize("terms", [
    INCLUSIONS + " If needed, there may be opportunities for financial assistance to participate in the school.",
    "The course fees cover meals and accommodation.",
    "The participation fee of USD $800 covers travel costs.",
    "Accommodation is covered by the registration fee.",
])
def test_price_inclusions_are_not_funding(terms):
    row = _candidate(terms)
    assert row.fee == "USD $800" and "registration fee of USD $800" in row.fee_evidence
    assert row.funding_available is None and not row.funding_type and not row.funding_evidence
    assert not recommendation_funding(row)
    facts = benefit_facts(terms)
    for benefit in ("accommodation", "meals", "travel"):
        assert benefit_status(facts, benefit) == "unknown"


@pytest.mark.parametrize(("offer", "status"), [
    ("The institute covers accommodation for all participants.", "offered"),
    ("Eligible participants may apply for a travel grant.", "conditional"),
])
def test_fee_does_not_hide_a_separate_award(offer, status):
    row = _candidate(INCLUSIONS + " " + offer)
    assert row.funding_available and row.funding_evidence == offer
    assert financial_terms(row).support_status == status
