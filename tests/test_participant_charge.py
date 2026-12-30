from dataclasses import replace
from datetime import date

import pytest
from bs4 import BeautifulSoup

from research_school_radar.extract import extract_candidate
from research_school_radar.fee_extraction import (
    _extract_fee, _fee_to_eur, fee_conflicts_with_evidence, required_participant_fee,
)
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date


DAY = date(2026, 12, 30)
START = date(2027, 6, 1)
PROFILE = {"hard_filters": {"minimum_duration_days": 4},
           "financial_access": {"approximate_currency_to_eur": {"EUR": 1, "USD": .95, "CHF": 1.1}}}
TABLE = ("Program Fees (2027) Tuition $4,750 Transcript Fee* $350 "
         "Health & Evacuation Insurance $135 Room & Board $2,085 TOTAL: $7,320")
APPLICATION = "Application Fee: There is a $45 fee to submit an online application."
PACKAGE = ("Fee 750 € – full board and lodging for 6 nights, training, materials. "
           "Transfer the contribution fee of 750 € covering full accommodation and meals "
           "for 7 days / 6 nights, plus training, materials and excursions.")


def course(terms):
    source = Source("School of Archaeology", "https://research.example.edu/excavation/", "1",
                    "North America", "research_training_provider")
    title = "Archaeology Field School 2027"
    html = (f"<h1>{title}</h1><p>In-person training, June 1–7, 2027.</p>"
            f"<p>Application deadline: February 1, 2027. Apply now.</p><p>{terms}</p>")
    p = Page(source.url, title, BeautifulSoup(html, "html.parser").get_text(" "), html, source, DAY)
    return apply_hard_filters(extract_candidate(p, PROFILE, as_of=DAY), PROFILE)


@pytest.mark.parametrize("terms", [TABLE + " " + APPLICATION, APPLICATION + " " + TABLE])
def test_full_bill_beats_application_charge_in_both_orders(terms):
    with evaluation_date(DAY):
        row = course(terms)
        assert row.fee == _extract_fee(terms) == "$7,320"
        assert row.fee_eur == 6954 and row.fee_evidence == TABLE
        assert not row.failed_hard_conditions and not public_tier(row)
    assert fee_conflicts_with_evidence("$45", terms)
    assert fee_conflicts_with_evidence("$350", terms)
    assert not fee_conflicts_with_evidence("USD 7320", terms)


@pytest.mark.parametrize("application", [APPLICATION, "Application fee: $45.", "$45 fee to submit an application."])
def test_submission_price_cannot_be_used_to_fill_tuition(application):
    assert not _extract_fee(application)
    assert fee_conflicts_with_evidence("$45", application)
    terms = application + " Course fee: $750."
    assert _fee_to_eur(_extract_fee(terms), PROFILE) == 712.5
    assert not fee_conflicts_with_evidence("$750", terms)


@pytest.mark.parametrize("bad", [
    TABLE.replace("$350", "€350"), TABLE.replace("$7,320", "$320"),
    TABLE.replace("2027", "2026"), TABLE.replace("TOTAL:", "Deposit:"), TABLE + " " + TABLE,
    PACKAGE.replace("of 750", "of 75"), PACKAGE.replace("/ 6 nights", "/ 7 nights"),
    "Pricing VAT Incl. = R120,750.00",
])
def test_unverifiable_total_never_leaks_to_unpriced_directory(bad):
    with evaluation_date(DAY):
        row = course(bad)
        assert row.source_conflicts and not public_tier(row)


def test_training_package_price_and_targeted_exemption_are_not_free_for_everyone():
    with evaluation_date(DAY):
        row = course(PACKAGE)
        assert row.fee_eur == 750 and row.fee_evidence in PACKAGE
        assert public_tier(row) == "self-funded"
    offer = ("The course is free of charge for postgraduate students. "
             "Postdoc and non-academic participation costs CHF 1000.")
    assert required_participant_fee(offer, start=START) == {"fee": "CHF 1000", "fee_evidence": offer}


def test_need_based_travel_remains_competitive():
    with evaluation_date(DAY):
        row = course("Travel & accommodation grants are available for a limited number of participants "
                     "in need of financial assistance, with a preference given to students residing "
                     "in low-income countries.")
        assert "preference" in row.funding_evidence
        assert public_tier(row) == "competitive"
        assert not public_tier(replace(row, source_conflicts=["contradictory fee"]))
