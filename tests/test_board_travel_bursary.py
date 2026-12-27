from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.extract import sample_candidate
from research_school_radar.financial_evidence import benefit_facts
from research_school_radar.financial_normalization import (
    board_and_travel_bursary, financial_terms, recommendation_funding,
)
from research_school_radar.localization import financial_summary_zh
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_components import financial_summary_short


BOARD = ("Accommodation and meals will be provided, but delegates will have to cover "
         "the cost for their travel to Palma.")
AWARD = "ISCHE travel bursaries are available to students from low-GDP countries."


def candidate(quote=BOARD + " " + AWARD):
    with evaluation_date(date(2026, 12, 28)):
        return replace(
            sample_candidate({}), fee="free of charge", fee_eur=0,
            fee_evidence="Participation in the conference is free of charge .",
            funding_available=True, funding_evidence=quote, funding_scope=quote,
            funding_type=["accommodation support", "meals", "bursary"],
        )


def test_guaranteed_board_and_restricted_travel_remain_distinct_in_both_languages():
    item = candidate()
    travel = [fact for fact in benefit_facts(item.funding_evidence) if fact.benefit == "travel"]
    assert [fact.status for fact in travel] == ["not_covered", "conditional"]
    assert travel[1].evidence == AWARD
    terms = financial_terms(item)
    assert terms.accommodation == terms.meals == "covered"
    assert terms.travel_support == "conditional"
    assert recommendation_funding(item)
    assert not recommendation_funding(candidate(AWARD))
    assert financial_summary_short(item) == (
        "No participation fee · Accommodation and meals provided · Participants pay for travel · "
        "Students from low-GDP countries may qualify for ISCHE travel bursaries"
    )
    assert financial_summary_zh(item) == (
        "免参加费 · 提供食宿 · 差旅自理 · 来自低 GDP 国家的学生有机会获得 ISCHE 差旅补助"
    )


def test_limited_discount_preserves_the_ordinary_price():
    quote = "A limited number of scholarships, in the form of fee discounts, are available."
    item = replace(candidate(), fee="€500", fee_eur=500, fee_evidence="Registration fee €500",
                   funding_scope="", funding_evidence=quote, funding_type=["scholarship"])
    assert not recommendation_funding(item)
    assert financial_summary_short(item) == "€500 · A limited number of participants may receive a fee discount"
    assert financial_summary_zh(item) == "费用 €500 · 少数参加者可获费用减免"
    restricted = replace(item, funding_scope="Residents only")
    assert "少数参加者" not in financial_summary_zh(restricted)
    assert "Residents only" in financial_summary_short(restricted)


def test_do_not_substitute_another_award_audience_or_infer_a_sponsor():
    quote = BOARD + " Travel bursaries are available to students from low-income countries."
    item = candidate(quote)
    assert financial_summary_short(item).endswith("Students from low-income countries may qualify for travel bursaries")
    assert financial_summary_zh(item).endswith("来自低收入国家的学生有机会获得差旅补助")
    assert financial_summary_zh(replace(item, financial_note_zh="经核实的费用说明")) == "经核实的费用说明"


@pytest.mark.parametrize("prefix", ["No", "Previously", "NO", "PREVIOUSLY", "It is not true that ISCHE"])
def test_ambiguous_bursary_does_not_override_explicit_travel_cost(prefix):
    item = candidate(BOARD + " " + AWARD.replace("ISCHE", prefix))
    assert financial_terms(item).travel_support == "not_covered"
    assert board_and_travel_bursary(item) is None


@pytest.mark.parametrize("change", [
    {"funding_evidence": BOARD}, {"funding_available": None}, {"funding_scope": "Selected participants only."},
    {"fee_eur": 100}, {"fee_evidence": "Registration is free."}, {"fee": "Fee to be confirmed"},
])
def test_partial_or_conflicting_evidence_cannot_trigger_a_fee_free_package_summary(change):
    item = replace(candidate(), **change)
    assert board_and_travel_bursary(item) is None
    assert "No participation fee" not in financial_summary_short(item)
    assert "免参加费" not in financial_summary_zh(item)
