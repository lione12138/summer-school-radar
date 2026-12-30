import pytest

from research_school_radar.fee_extraction import _extract_fee, _fee_to_eur, fee_conflicts_with_evidence

PROFILE = {"financial_access": {"approximate_currency_to_eur": {"EUR": 1}}}
ESTIMATE = ("Estimated accommodation and living costs: €80 per day Programme March 2027: "
            "Online preparatory sessions 5 April: Welcome to Namur 6 April: Euro Space Center")
CONCESSION = "Selected participants pay a reduced fee of €100."


@pytest.mark.parametrize(("text", "price"), [
    (ESTIMATE, "€80"),
    (ESTIMATE, "€2027"),
    ("Housing costs: 80 EUR/night Programme 2027", "EUR 80"),
    (CONCESSION, "€100"),
])
def test_estimate_and_selected_discount_are_not_general_prices(text, price):
    assert _extract_fee(text) == ""
    assert fee_conflicts_with_evidence(price, text)


@pytest.mark.parametrize("text", [
    "Course fee: €620 " + ESTIMATE,
    ESTIMATE + " Registration fee: €620.",
    CONCESSION + " Course fee: €620.",
    "Participation fee: €620. " + CONCESSION,
    "Registration fee: €620 per day including accommodation.",
])
def test_real_course_charge_is_retained(text):
    fee = _extract_fee(text)
    assert _fee_to_eur(fee, PROFILE) == 620
    assert not fee_conflicts_with_evidence("€620", text)
    if "€80" in text:
        assert fee_conflicts_with_evidence("€80", text)
