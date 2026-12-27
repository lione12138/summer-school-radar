"""A reduced student rate must not be presented as the general registration fee."""
from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.discovery_content import prepare_discovery_page
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import fee_options
from research_school_radar.localization import financial_summary_zh
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date


DAY = date(2026, 12, 28)
CREDIT = "ABC in collaboration with the Coastal Research Laboratory (CRL) and OceanNet"
FEES = "Registration Fees Master’s students: €50 All other participants: €80"
HTML = f"""<main><h1>ABC Summer School 2027: Coastal Dynamics</h1>
<p>Join an intensive Summer School organised by {CREDIT}.</p>
<p>The Summer School will take place at the University of Glasgow, Scotland, from 4 to 9 July 2027 .</p>
<p>Applications for graduate students are open. Application deadline: 15 February 2027.</p>
<p>{FEES}</p><p>The registration fee includes lunches.</p></main>"""


def parse(html):
    src = Source("Search", "https://example.edu/school", "discovery", "global", "search_result")
    page = prepare_discovery_page(Page(src.url, "", "", html, src, DAY))
    profile = {"financial_access": {"approximate_currency_to_eur": {"EUR": 1.0}}}
    with evaluation_date(DAY):
        row = apply_hard_filters(extract_candidate(page, profile), profile)
        assert not public_tier(row)
        return row, public_tier(replace(row, discovery_verified=True))


def test_registration_terms_keep_both_audiences_and_the_organizer_credit():
    row, tier = parse(HTML)
    assert row.organizer == CREDIT and row.location == "University of Glasgow, Scotland"
    assert row.fee_evidence == FEES
    assert [(o.conditions, o.amount, o.currency) for o in fee_options(row.fee)] == [
        ("for Master’s students", 50, "EUR"), ("for all other participants", 80, "EUR"),
    ]
    assert "EUR 50 for Master’s students / EUR 80 for all other participants" in row.financial_summary
    assert "硕士生 EUR 50，其他参与者 EUR 80" in financial_summary_zh(row)
    assert row.fee_eur == 80 and not row.funding_available and tier == "low-fee"


@pytest.mark.parametrize("heading", ["Registration Fees", "Registration Fee:", "Participation fee –"])
def test_student_discount_does_not_make_a_high_regular_rate_recommended(heading):
    row, tier = parse(HTML.replace("Registration Fees", heading).replace("€50", "50 EUR").replace("€80", "650 EUR"))
    assert row.fee_eur == 650 and tier == "self-funded"


@pytest.mark.parametrize("fees", [
    FEES.replace("€", "$"), FEES.replace("€80", "GBP 80"), FEES.replace("€50", "€90"),
    FEES + " per day.", FEES + ". Tuition fee: €900.", FEES + ". Separate tuition applies.",
    FEES + ". No registration fee.", FEES + ". Tuition is billed separately.",
    FEES + ". Tuition is excluded.", FEES + ". Registration is free.", FEES + ". All other participants: TBD.",
    FEES.replace("€80", "80"), FEES.replace("€80", "MYR 700"), FEES.replace("€80", "TBD"),
])
def test_unresolved_rates_stay_private_even_with_discovery_approval(fees):
    row, tier = parse(HTML.replace(FEES, fees))
    assert row.source_conflicts and not row.fee and row.fee_eur is None and not tier


@pytest.mark.parametrize("html", [
    HTML.replace("ABC Summer School", "XYZ Summer School"),
    HTML.replace("intensive Summer School", "intensive Winter School"),
    HTML.replace("</main>", "<p>Another course organised by DEF.</p></main>"),
])
def test_a_credit_for_another_school_or_ambiguous_credit_cannot_supply_the_organizer(html):
    row, _ = parse(html)
    assert not row.organizer
