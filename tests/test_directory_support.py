"""The same award, requirements and sources must survive every directory projection."""
from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.application_brief import application_checklist
from research_school_radar.extract import sample_candidate
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_filters import filter_values, render_filters, support_types
from research_school_radar.site_home_page import _candidate_row
from research_school_radar.site_public_api import public_api_payload


HOME = "https://research.example.edu/summer"
PACKAGE = ("Students accepted to the REU program will receive the following financial support: "
           "Travel cost support (upto $930). Stipend of $650/wk (with the final paycheck dispersed upon "
           "receipt of the final research paper). University of Alaska Anchorage dormitory housing. "
           "Food allowance $175/wk")
FLIGHTS = ("Amgen Scholars’ benefits include a stipend, round-trip air travel to Beijing, paid summer "
           "session tuition, housing, and meal allowance on campus.")


@pytest.fixture
def school():
    with evaluation_date(date(2026, 12, 30)):
        yield replace(
            sample_candidate({}), type="summer_research_programme", source_layer="1", programme_key="current", eligibility="",
            source_url=HOME, application_link=HOME, fee="", fee_eur=None, fee_evidence="",
            funding_available=True, funding_type=["stipend"], funding_evidence=PACKAGE, funding_scope="",
            start_date=date(2027, 6, 1), end_date=date(2027, 8, 9), duration_days=70, deadline=date(2027, 2, 1),
            deadline_status="open", evidence_sources={"funding": HOME, "application_materials": HOME},
            evidence_excerpts={"application_materials": "Please submit a CV and two recommendation letters."},
        )


def test_meal_allowance_and_references_match_in_api_card_counts_and_search(school):
    fields = filter_values(school)
    assert fields["condition"] == "documents|references"
    assert fields["benefit"] == "salary|lodging|travel|meals"
    record, = public_api_payload([school])["opportunities"]
    assert record["application_checks"] == fields["condition"].split("|")
    assert record["benefits"] == fields["benefit"].split("|")
    assert school.funding_type == ["stipend"]
    card = BeautifulSoup(_candidate_row(school, "funded"), "html.parser").tr
    for key in ("condition", "benefit"):
        assert card["data-" + key] == fields[key]
    assert "2 封推荐信" in card["data-search"] and "letters" in card["data-search"]
    forms = next(item for item in record["application_brief"] if item["key"] == "documents")
    assert (forms["label"], forms["label_zh"]) == ("Forms and documents", "申请材料与表格")
    assert forms["label_zh"] in card["data-search"] and "cv" in card["data-search"]
    assert "$175" in str(card.select_one('template[data-support="meals"]'))
    assert "提交研究论文" in str(card.select_one('template[data-support="salary"]'))
    assert "$930" in str(card.select_one('template[data-support="travel"]'))
    filters = BeautifulSoup(render_filters([school]), "html.parser")
    for facet, value in (("condition", "documents"), ("condition", "references"), ("benefit", "meals")):
        assert filters.select_one(f'#filter-{facet} option[value="{value}"]')["data-total"] == "1"


@pytest.mark.parametrize(("quote", "wanted", "excluded"), [
    (FLIGHTS, {"lodging", "travel", "meals"}, {"waiver"}),
    ("Stipend & Support UCR participants receive a $7,000 stipend over the course of the program, along with "
     "housing and meals provided at no cost during their residential stay.", {"lodging", "meals"}, {"travel"}),
    ("Travel support, accommodation, and food are provided for successful applicants.",
     {"lodging", "meals", "travel"}, set()),
    ("They will be sponsored by ESA to cover accommodation and meals, as well as up to €350 for travelling "
     "to Belgium.", {"lodging", "meals", "travel"}, set()),
    ("Accepted students receive a $5,000 payment, free housing, and reimbursement for round-trip travel "
     "expenses. You arrange for your own food and other living expenses.", {"lodging", "travel"}, {"meals"}),
    ("Students will receive a fellowship stipend ($15k - $20k) to cover living expenses and travel.",
     set(), {"travel", "meals"}),
    ("Students will receive a $7,500 stipend and an ORCA card for Seattle-area public transportation "
     "to use during the internship period.", set(), {"travel"}),
])
def test_specific_grants_keep_their_scope(school, quote, wanted, excluded):
    actual = set(support_types(replace(school, funding_evidence=quote)))
    assert wanted <= actual and not actual.intersection(excluded)


@pytest.mark.parametrize("changes", [
    {"duration_days": 69},
    {"funding_available": False}, {"source_conflicts": ["funding"]},
    {"evidence_excerpts": {"funding": "Tuition only."}},
    {"evidence_sources": {"funding": "https://news.example.net/overview"}},
    {"source_layer": "discovery", "discovery_verified": False},
    {"funding_evidence": FLIGHTS + " Subject to a separate award."},
    {"funding_evidence": "An annual stipend.", "funding_scope": "Meals provided."},
])
def test_no_meal_grant_from_uncited_or_modified_terms(school, changes):
    row = replace(replace(school, funding_evidence=FLIGHTS), **changes)
    assert "meals" not in support_types(row)


def test_paid_board_is_not_a_grant_even_when_a_label_mentions_meals(school):
    paid = replace(school, funding_type=["stipend", "meals", "housing"],
                   fee="The fee includes meals and accommodation.", fee_eur=250,
                   funding_evidence="Students may apply for a stipend.")
    assert support_types(paid) == ["salary"]
    assert not application_checklist(replace(school, deadline_status="closed")).checks


def test_shared_airfare_and_personal_costs_need_both_tables(school):
    from research_school_radar.residential_costs import shared_airfare
    from research_school_radar.site_evidence import _official_evidence

    route = "round-trip airfare between the intern’s place of residence (location of school) and Japan"
    grant = ("The GEO-LAB2027 is not a fully-funded program. The costs will be shared between ESI and "
             f"participants as follows. Costs supported by ESI The {route} "
             "(actual expenses up to 120,000 JPY) Travel insurance")
    costs = (f"Costs covered by the participants Any amount exceeding 120,000 JPY of the {route} "
             "Domestic travel expenses Accommodation fee (approx. 65,000 JPY for 69 nights per person) "
             "for ESI Guest House Living and miscellaneous expenses")
    row = replace(
        school, title="Summer Internship (GEO-LAB)", registry_id=HOME, funding_type=["travel grant"],
        evidence_sources={"funding": HOME, "funding_scope": HOME},
        evidence_excerpts={"funding_scope": costs}, funding_evidence=grant, funding_scope=costs,
    )
    assert _official_evidence(row)["funding_scope"]["text"] == costs
    offer, = public_api_payload([row])["opportunities"]
    assert offer["benefits"] == ["travel"] and offer["fee_eur"] is None
    assert "120,000 JPY" in offer["financial_summary_zh"] and "自理" in offer["financial_summary_zh"]
    assert "65,000 JPY" in offer["financial_summary"]
    notes = {n["key"]: n for n in offer["application_brief"]}
    assert "69 晚约 65,000 JPY" in notes["accommodation"]["zh"]
    assert "120,000 JPY" in notes["travel"]["en"] and "Travel insurance" in notes["travel"]["en"]
    for changed in (costs.replace("120,000", "150,000"), costs.replace("ESI", "GEO"), costs.replace("69", "65"),
                    costs.replace("Japan", "Canada"), costs + " A fee may apply."):
        assert not shared_airfare(replace(row, funding_scope=changed, evidence_excerpts={"funding_scope": changed}))
    for other in (replace(row, evidence_sources={"funding": HOME, "funding_scope": HOME + "/another"}),
                  replace(row, evidence_excerpts={}), replace(row, funding_evidence=grant.replace("2027", "2026")),
                  replace(row, fee="USD 250"), replace(row, source_conflicts=["funding"])):
        assert not shared_airfare(other)
        assert "funding_scope" not in _official_evidence(other)
