"""The student exemption and optional housing package must not set the ordinary fee."""
from dataclasses import replace

import pytest

from research_school_radar.fee_extraction import _fee_to_eur
from research_school_radar.financial_normalization import fee_options
from research_school_radar.linked_costs import external_fee_table
from test_linked_programme import PROFILE, ROOT, page


PROOF = "Fee eligibility is subject to proof of status, such as a valid student card."
TABLE = f"""
<h2>Participation fees</h2>
<table>
<thead><tr><th>Participant</th><th>Participation fee</th></tr></thead>
<tbody>
<tr><td>Students of the Université Paris-Saclay</td><td><strong>Free</strong></td></tr>
<tr><td>External participants — without accommodation</td><td><strong>€900</strong></td></tr>
<tr><td>External participants — with accommodation*</td><td><strong>€2,000</strong></td></tr>
</tbody></table>
<p>*The accommodation package additionally includes housing, from July 4 to July 11, 2027.</p>
<p>{PROOF} Participation fees include lunches.</p>
"""


def test_external_price_keeps_both_options_and_restricted_exemption():
    source = page(ROOT, TABLE)
    terms = external_fee_table(source, PROFILE)
    assert set(terms) == {"fee", "fee_eur", "fee_evidence"}
    assert terms["fee_eur"] == 900
    assert _fee_to_eur(terms["fee"], PROFILE) == terms["fee_eur"]
    options = fee_options(terms["fee"])
    assert [(o.currency, o.amount) for o in options] == [("EUR", 900), ("EUR", 2000), ("EUR", 0)]
    assert "without accommodation" in options[0].conditions
    assert "with accommodation" in options[1].conditions
    assert "paris-saclay" in options[2].conditions
    assert terms["fee"] == (
        "External participants — without accommodation €900 / External participants — with accommodation €2,000"
        " / Students of the Université Paris-Saclay Free"
    )
    assert terms["fee_evidence"] in source.text
    assert terms["fee_evidence"].endswith(PROOF)
    assert not external_fee_table(replace(source, stale_if_error=True), PROFILE)
    assert not external_fee_table(replace(source, text=source.text.replace("€900", "€110")), PROFILE)


def test_other_university_and_reversed_package_order():
    source = page(ROOT, TABLE.replace("the Université Paris-Saclay", "River University")
                  .replace("without accommodation", "with housing").replace("with accommodation*", "without housing")
                  .replace("€900", "EUR 1,200").replace("€2,000", "EUR 500").replace(PROOF, ""))
    terms = external_fee_table(source, PROFILE)
    assert terms["fee_eur"] == 500
    assert terms["fee"].startswith("External participants — without housing EUR 500")
    assert "Students of River University Free" in terms["fee_evidence"]


@pytest.mark.parametrize(("old", "new"), [
    ("<table>", "<table hidden>"), ("<tbody>", '<tbody aria-hidden="true">'),
    ("<strong>Free", '<strong style="display:none">Free'), ("€900", "<del>€900</del>"),
    ("<td>External", '<td rowspan="2">External'), ("<th>Participant", "<th>Scholarship"),
    ("Students of the Université Paris-Saclay", "All students"), ("Free", "On request"),
    ("without accommodation", "with accommodation"), ("with accommodation*", "with travel"),
    ("€2,000", "$2,000"), ("€2,000", "€800"), ("€900", "€0"), ("€900", "From €900"),
    ("€900", "€900 per week"), ("€900", "€900 to €950"),
    ("</tbody>", "<tr><td>Guests</td><td>Free</td></tr></tbody>"),
    (PROOF, "Provisional fees."), (PROOF, "An additional fee is payable."),
    (PROOF, "All participants must pay a mandatory charge."), (PROOF, "A deposit of €25 applies."),
    (PROOF, "Registration fee EUR 150."), (PROOF, "Prices subject to change."),
])
def test_hidden_ambiguous_or_incomplete_table_is_not_an_ordinary_fee(old, new):
    assert external_fee_table(page(ROOT, TABLE.replace(old, new)), PROFILE) == {}
