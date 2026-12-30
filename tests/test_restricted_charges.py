"""Targeted waivers and compulsory payments must survive the entire public projection."""
from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.application_brief import application_brief
from research_school_radar.extract import extract_candidate
from research_school_radar.fee_extraction import _extract_fee, fee_conflicts_with_evidence, required_participant_fee
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms, student_prices
from research_school_radar.localization import financial_summary_zh
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date


DAY = date(2026, 12, 30)
PROFILE = {"hard_filters": {"minimum_duration_days": 4},
           "financial_access": {"approximate_currency_to_eur": {"EUR": 1, "CHF": 1.1}}}
WAIVER = ("The course is free of charge for 3rd year Bsc, Msc, and PhD students. "
          "Postdoc and non-academic participation costs CHF 1000.")
REQUIRED = ("Your participation will be confirmed upon payment of the €85 lunch fee. "
            "There is no registration fee. Registration includes: coffee breaks and materials. "
            "A 85 EUR lunch fee needs to be paid at the registration phase.")
AWARD = ("Participants need to make their own arrangements for: Accommodation (support searching for accommodation) "
         "Travel to and from the school Bursaries The school is able to offer a small number of bursaries "
         "between 85 EUR and 300 EUR that can only be used to support expenses related to attendance.")


def course(terms):
    source = Source("School of Geography", "https://example.edu/course", "1", "Europe", "research_training_provider")
    title = "Cartography Summer School 2027"
    text = f"{title}. In-person, June 1–12, 2027. Application deadline: January 25, 2027. Apply now. {terms}"
    page = Page(source.url, title, text, f"<p>{text}</p>", source, DAY)
    return apply_hard_filters(extract_candidate(page, PROFILE, as_of=DAY), PROFILE)


def test_student_waiver_preserves_ordinary_price_and_self_paid_expenses():
    with evaluation_date(DAY):
        item = course(WAIVER + " Participants are responsible for arranging and covering their accommodation, "
                      "travel to and from the school, and meals throughout the program.")
        assert public_tier(item) == "self-funded" and item.fee_eur == 1100
        assert not public_tier(replace(item, duration_days=7))
        assert item.fee_evidence == WAIVER and item.fee == _extract_fee(WAIVER) == "CHF 1000"
        assert "PhD students" in item.financial_summary and "CHF 1000" in item.financial_summary
        assert "博士后及非学术人员 CHF 1000" in financial_summary_zh(item)
        rows = {r["key"]: r["zh"] for r in application_brief(item)}
        assert "免课费" in rows["fee"] and rows["accommodation"] == rows["meals"] == rows["travel"] == "自理"
        assert student_prices(replace(item, fee="CHF 100")) is None
        assert fee_conflicts_with_evidence("free of charge", WAIVER)


def test_mandatory_lunch_and_limited_award_are_separate():
    with evaluation_date(DAY):
        item = course(REQUIRED + " " + AWARD)
        assert public_tier(item) == "competitive" and item.fee_eur == 85
        assert item.fee_evidence in REQUIRED and item.fee == _extract_fee(REQUIRED) == "85 EUR"
        terms = financial_terms(item)
        assert (terms.cost_status, terms.support_status) == ("paid", "conditional")
        assert terms.accommodation == terms.travel_support == "unknown"
        assert "Mandatory lunch fee 85 EUR" in item.financial_summary
        assert "€85–300" in financial_summary_zh(item)
        assert [r["zh"] for r in application_brief(item) if r["key"] == "fee"] == ["免注册费 · 须付午餐费 85 EUR"]
        assert student_prices(replace(item, fee_eur=0)) is None
        assert fee_conflicts_with_evidence("no registration fee", REQUIRED)
        assert not fee_conflicts_with_evidence("EUR 85", REQUIRED)


@pytest.mark.parametrize("terms", [
    REQUIRED.replace("€85", "€95"), REQUIRED.replace("€85", "£85"),
    REQUIRED.replace("needs to be paid", "can be paid"),
    WAIVER + " Other participants pay CHF 1300.", WAIVER.replace("CHF 1000.", "CHF 1000 per week."),
])
def test_inconsistent_or_unverified_charges_are_not_free(terms):
    with evaluation_date(DAY):
        item = course(terms)
        assert item.source_conflicts and not public_tier(item) and not _extract_fee(terms)


def test_unrelated_roles_and_service_labels_are_supported_but_optional_charges_are_not_mandatory():
    assert required_participant_fee("Participation is free for doctoral students. Other participants pay €600.")["fee"] == "€600"
    assert _extract_fee("Registration is free. The €50 materials fee is mandatory.") == "€50"
    assert _extract_fee("No registration fee. The €85 lunch fee is optional.") == "No registration fee"
