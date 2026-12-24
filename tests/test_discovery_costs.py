from datetime import date

import pytest

from research_school_radar.discovery_content import discovery_overrides, prepare_discovery_page
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_evidence import benefit_facts, benefit_status
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.run_date import evaluation_date


DAY = date(2026, 12, 24)
PROFILE = {"financial_access": {"approximate_currency_to_eur": {"EUR": 1}, "maximum_unfunded_fee_eur": 400}}


def _page(text):
    source = Source("Discovery", "https://uni.edu/summer-school-2027/apply", "discovery", "global", "search_result")
    html = f"""<main><h1>Application / Cost / Terms of Registration</h1>
        <p>Education Summer School 2027. In person, 28 June - 2 July 2027.</p>
        <p>Application deadline: 15 January 2027.</p><p>{text}</p></main>"""
    return prepare_discovery_page(Page(source.url, "", "", html, source, DAY))


def _costs(text):
    with evaluation_date(DAY):
        record = extract_candidate(_page(text), PROFILE)
        assert record is not None
        return apply_hard_filters(record, PROFILE)


def test_residence_tiers_keep_both_conditions_and_separate_optional_lodging_from_participation():
    from research_school_radar.localization import financial_summary_zh
    from research_school_radar.site_components import financial_summary_short
    prices = ("Participation fee (without accommodation) is 60 € for participants who are currently living "
              "in Low GDP Countries* and 155 € for participants from High GDP countries.")
    payment = "Participants must cover their travel costs."
    record = _costs(f"{prices} Optional lodging totals 295 € or 390 €. {payment} See the FAQ for more details.")
    assert record.fee_evidence == prices
    assert record.fee_eur == 155
    assert "without accommodation" in record.fee
    options = financial_terms(record).fee_options
    assert [(o.currency, o.amount) for o in options] == [("EUR", 60), ("EUR", 155)]
    assert "living in Low GDP Countries" in options[0].conditions
    assert "High GDP countries" in options[1].conditions
    assert record.funding_available is False and not record.funding_type
    assert record.funding_evidence == payment
    assert financial_terms(record).travel_support == "not_covered"
    assert financial_terms(record).accommodation == "unknown"
    assert financial_terms(record).meals == "unknown"
    assert record.financial_access_status == "low-fee"
    label = financial_summary_zh(record)
    assert all(term in label for term in ("现居低 GDP 国家的参与者 EUR 60", "来自高 GDP 国家的参与者 EUR 155", "不含住宿", "差旅自理"))
    assert "Participants pay for travel" in financial_summary_short(record)
    record.funding_evidence = ""
    assert financial_terms(record).travel_support == "unknown"
    assert "差旅自理" not in financial_summary_zh(record)


@pytest.mark.parametrize("a,b", [(70, 600), (600, 70)])
def test_reduced_rate_alone_cannot_make_the_course_low_fee(a, b):
    record = _costs(f"Registration fee: EUR {a} for residents of low-income countries "
                    f"and EUR {b} for residents of high-income countries.")
    assert record.fee_eur == 600 and record.financial_access_status == "self-funded"


def test_fee_override_needs_two_unambiguous_prices_for_one_participant_charge():
    for text in (
        "Travel grants: EUR 90 for residents of low-income countries and EUR 50 for residents of high-income countries.",
        "Tuition fee: EUR 40 for residents of low-income countries and USD 90 for residents of high-income countries.",
        "Tuition fee: EUR 50 for residents of low-income countries and EUR 90 for residents of high-income countries "
        "and EUR 450 for everyone else.",
    ):
        assert "fee" not in discovery_overrides(_page(text))


def test_payer_check_is_local_to_travel_and_does_not_hide_a_real_award():
    for offer, expected in (("A limited number of scholarships are available.", "scholarship"),
                            ("Accommodation is covered.", "accommodation support"),
                            ("Travel grants are available to selected students.", "travel grant")):
        record = _costs(f"Participants must cover their travel costs. {offer}")
        assert record.funding_type == [expected]
        assert record.funding_available is True and record.funding_evidence == offer
    facts = benefit_facts("Participants must cover their travel costs and accommodation is covered by the host.")
    assert benefit_status(facts, "travel") == "not_covered"
    assert benefit_status(facts, "accommodation") == "covered"
    record = _costs("The organizers will cover travel costs.")
    assert record.funding_available is True and record.funding_type == ["travel grant"]


def test_a_grant_for_participants_is_not_a_payment_by_participants():
    award = "Grants for participants cover travel costs."
    record = _costs(award)
    assert record.funding_available is True and record.funding_evidence == award
    assert financial_terms(record).travel_support == "offered"
    assert _costs("Participants cover their own travel costs.").funding_available is False
