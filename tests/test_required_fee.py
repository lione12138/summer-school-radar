import pytest

from research_school_radar.fee_extraction import _fee_to_eur, required_participant_fee
from research_school_radar.financial_normalization import fee_options


PREAMBLE = "Plan your costs, including registration fees and travel costs. "
CHARGE = "As part of registration, participants will be required to pay a registration fee of "


@pytest.mark.parametrize("code", ["USD", "CAD", "SGD", "AUD"])
def test_required_price_after_a_list_of_costs_preserves_the_original_dollar_currency(code):
    text = PREAMBLE + CHARGE + f"{code} $800 . This fee covers meals and accommodation."
    terms = required_participant_fee(text)
    price = terms["fee"]
    assert terms["fee_evidence"] in text and "pay a registration fee" in terms["fee_evidence"]
    assert price == f"{code} $800" and price in text
    assert _fee_to_eur(price, {"financial_access": {"approximate_currency_to_eur": {code: 0.95}}}) == 760
    [option] = fee_options(price)
    assert (option.currency, option.amount) == (code, 800)


@pytest.mark.parametrize("value", [
    "USD $800 per day.", "USD $800 or CAD $900.", "USD $800 for accommodation only.",
    "EUR $800.",
])
def test_ambiguous_price_cannot_override_an_unpriced_section(value):
    assert not required_participant_fee(PREAMBLE + CHARGE + value)
    assert not required_participant_fee("No participants must pay a course fee of USD $800.")


@pytest.mark.parametrize("other", [
    "Other participants must pay a course fee of USD $950.", "No registration fee.", "Course fee: USD 100.",
])
def test_contradictory_charges_block_publication(other):
    terms = required_participant_fee(PREAMBLE + CHARGE + "USD $800. " + other)
    assert not terms["fee"] and terms["source_conflicts"]
