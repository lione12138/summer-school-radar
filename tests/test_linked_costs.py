from types import SimpleNamespace

import pytest

from research_school_radar.financial_normalization import financial_terms, recommendation_funding
from research_school_radar.linked_costs import cost_fields


PROFILE = {"financial_access": {"approximate_currency_to_eur": {"EUR": 1, "USD": 0.92}}}


@pytest.mark.parametrize(("text", "expected"), [
    ("Fees Registration fee: €150. Accommodation costs EUR 500. Scholarships up to €800.", 150),
    ("What is the course fee? USD 200.", 184),
    ("How much is the registration fee? EUR 175.", 175),
    ("What are the fees? EUR 150.", 150),
    ("What is the course fee? The course fee is EUR 200.", 200),
    ("Registration fees Registration fee: EUR 175.", 175),
    ("Tuition fees There are no tuition fees.", 0),
    ("Fees Registration fee: Free.", 0),
    ("No registration fee will be charged.", 0),
    ("Fees The tuition fee is €150, including meals.", 150),
    ("Fees The participation fee is 150 EUR. Travel and accommodation are not included.", 150),
    ("Fees Registration is free but compulsory.", 0),
    ("There is no tuition fee.", 0),
    ("Participation is free of charge.", 0),
    ("Registration fee: €60 for residents of developing countries and €155 for residents of other countries.", 155),
    ("Participation fee (without accommodation) is 60 € for participants who are currently living "
     "in Low GDP Countries* and 155 € for participants from High GDP countries. Optional lodging totals 295 €.", 155),
])
def test_participant_charge_with_literal_evidence(text, expected):
    fields = cost_fields(text, "fees", PROFILE)
    assert fields.keys() == {"fee", "fee_eur", "fee_evidence"}
    assert fields["fee_eur"] == expected
    assert fields["fee"] and fields["fee_evidence"] in text
    assert "Scholarships" not in fields["fee_evidence"]


@pytest.mark.parametrize("text", [
    "Fees Scholarship of up to EUR 800.", "Accommodation fee: €150.", "Fees Deposit: €50.",
    "Registration fee: €150 deposit.", "Reduced registration fee: €150.",
    "Registration fee: €100 or €600.", "Registration fee: refundable deposit of €100.",
    "Fees Registration fee: €60 for residents of developing countries and USD 155 for residents of other countries.",
    "Registration fee: €150 per week.", "Registration fee: €150–300.",
    "Registration fee: €150. Course fee: €550.", "Registration fee: €150 for members only.",
    "Registration fee: €150. Other participants pay €600.", "Registration fee: CHF 100.",
    "There is no registration fee for scholarship holders.", "Participation is free if selected for a grant.",
    "Accommodation is free of charge.", "Is participation free? No.", "Registration is free for an account.",
    "Is the registration fee €150? Yes.", "Registration fee is not €150.", "Fee waiver of EUR 200.",
    "A grant for the course fee of €100.", "Membership registration fee: €150.",
    "Students get a registration fee of €30.", "Application fee: EUR 40.",
    "Registration fee: €100. The standard charge of €900 includes travel.",
    "Registration fee: €100. This is per day.", "No registration fee is waived.",
    "Registration is free. This applies to members only.",
    "Registration fee: €100. Additional mandatory fees apply.",
    "Registration is free but compulsory for scholarship holders.",
    "How much is the deposit? The course fee is EUR 100.",
])
def test_no_ambiguous_discount_or_unrelated_charges(text):
    assert cost_fields(text, "fees", PROFILE) == {}


@pytest.mark.parametrize(("text", "status", "kind"), [
    ("Funding All accepted participants receive a travel grant.", "offered", "travel grant"),
    ("Is financial support available? A limited number of scholarships are available.", "conditional", "scholarship"),
    ("Funding Two scholarships of up to €800 are available.", "conditional", "scholarship"),
    ("Eligible applicants may apply for travel grants.", "conditional", "travel grant"),
    ("Competitive fee waivers are offered to doctoral students.", "conditional", "fee waiver"),
    ("No funding is available. Participants must cover their own travel costs.", "not_offered", ""),
    ("Financial support is not available.", "not_offered", ""),
    ("Participants must cover all their own expenses.", "not_offered", ""),
    ("All participants must cover their own travel costs.", "not_offered", ""),
    ("Travel grants are available to selected students.", "conditional", "travel grant"),
    ("All participants will receive a scholarship if their proposal is selected.", "conditional", "scholarship"),
    ("Eligible participants may apply for a travel grant.", "conditional", "travel grant"),
    ("Two scholarships cover up to €800.", "conditional", "scholarship"),
    ("Accommodation and meals are covered for all participants.", "offered", "accommodation support"),
])
def test_awards_keep_their_actual_scope(text, status, kind):
    fields = cost_fields(text, "funding", PROFILE)
    assert fields["funding_evidence"] and fields["funding_evidence"] in text
    assert fields["funding_type"] == ([kind] if kind else [])
    assert not any(k.startswith("fee") for k in fields)
    row = SimpleNamespace(fee="", fee_eur=None, **{"funding_scope": "", **fields})
    assert financial_terms(row).support_status == status
    assert recommendation_funding(row) is (status == "offered")
    if "own travel" in text:
        assert "own travel" in fields["funding_evidence"]


@pytest.mark.parametrize("text", [
    "Funding", "Is funding available?", "See our scholarships page for available grants.",
    "Funding may be available.", "Travel grants might be available.",
    "Free registration.", "Registration is free but compulsory.",
    "Scholarships up to €800.", "Funding is available from your employer.",
    "No funding is available. All participants receive a travel grant.",
    "Scholarships are no longer available.", "Are scholarships available? No.",
    "Limited scholarships were available last year.",
    "Limited places are available. Scholarship recipients should contact the office.",
    "All students must bring ID. Scholarship application forms are available.",
    "Funding All students receive free registration.",
    "Funding Accommodation and meals are covered by all participants.",
    "All students must pay registration. Scholarships are available.",
    "All students are not guaranteed scholarships.",
    "All students must cover travel costs. A scholarship may be offered.",
    "All participants receive a stipend from their home university.",
    "No funding is available to visiting students.",
    "Travel grant applications are open to all students.",
    "No funding is available. Are travel grants available? Limited travel grants are available.",
    "What is the fee? Travel grants are available to eligible students.",
    "All students receive a travel grant. Conditions apply.",
])
def test_unknown_or_conflicting_funding_is_not_an_offer(text):
    assert cost_fields(text, "funding", PROFILE) == {}


def test_role_is_authoritative():
    assert cost_fields("Registration fee: €150.", "dates", PROFILE) == {}
