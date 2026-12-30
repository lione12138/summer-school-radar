from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.application_fees import fee_note
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms, student_prices
from research_school_radar.localization import financial_summary_zh
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.registered_call import labelled_call
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 30)
PROFILE = {"hard_filters": {"minimum_duration_days": 4, "require_funding_or_low_fee": True},
           "financial_access": {"approximate_currency_to_eur": {"EUR": 1}}}
LAB = "Undergraduate School on Experimental Optics"
SCHOOL = "History of Education Summer School 2027"
LINK = "https://lab-example.slideroom.com/#/permalink/program/91234"
CALL = f"""<main><h1>{LAB}</h1>
The {LAB} (USEO) is a two-week program on theory and experiment
aimed primarily at students one year away from completing their undergraduate studies.
The lectures and experiments are geared toward physics majors, though all interested students are invited to apply.
USEO is held annually at the University of Lakes since 2015.
Summer school offers:
<ul><li>Two weeks of in-depth lectures and lab activities at the Institute for Optics (IFO)</li>
<li>Paid summer research opportunities available through Undergraduate Research Awards</li>
<li>No cost to students and travel bursaries available</li></ul>
USEO 2027 will be held from May 31 to June 11, 2027. Applications will be due Sunday, January 3, 2027.
Late applications will not be considered. References are due Wednesday, January 6, 2027.
<a href="{LINK}">DEADLINE JANUARY 3, 2027 Apply to USEO 2027</a>
</main>"""
PARTNERS = f"""<main><h1>{SCHOOL}</h1>Recent historical scholarship is a topic of discussion.
Applications are open from 19 October, 2026. Deadline for applications is January 3, 2027 (23:59 CEST).
Registration fee : Registration is free for students from the following participating universities:
Lake College (Belgium), River Institute (Norway) and the University of South Bay (Sweden).
The registration fee for students from universities other than the listed above is € 450.
The registration fee includes : Coffee breaks, lunches, welcome reception and dinner.
Please note that the costs associated with travel and accommodation are not included in the registration fee
and should be covered by the participants themselves
Cancellations before April 1 will be refunded (minus a € 25 administrative cost).
The on-site program, taking place in the city center of Lakes, will start on Monday July 5 and will end on Friday
July 9, 2027. Prior, one online preparatory meeting will take place in the first week of July.
An online closing session will take place the week after.
Location : The on-site program of the Summer School will take place at VHI in Lakes.
</main>"""


def school(html):
    source = Source("University of Lakes", "https://example.edu/school", "1", "Europe", "research_training_provider",
                    programme_key="lab-school", health_id="lab-school", follow_links=False)
    title = LAB + " | Institute for Optics | University of Lakes" if LAB in html else SCHOOL
    return Page(source.url, title, clean_space(BeautifulSoup(html, "html.parser").get_text(" ")), html, source, DAY)


def record(html, today=DAY):
    page = school(html)
    with evaluation_date(today):
        row, = extract_with_programme_evidence([page], PROFILE)
        row = apply_hard_filters(row, PROFILE)
        for quote in (row.mode_evidence, row.deadline_evidence, row.fee_evidence, row.funding_evidence):
            assert quote in page.text
        return row, public_tier(row)


def test_annual_lab_call_keeps_references_and_separate_research_awards_out_of_admission_terms():
    row, tier = record(CALL)
    assert tier == "competitive" and row.location == "University of Lakes" and row.mode == "in-person"
    assert row.application_link == LINK and row.deadline == date(2027, 1, 3)
    assert "January 6" in row.deadline_evidence
    assert row.fee_eur == 0 and "Paid summer research" not in row.funding_evidence
    assert financial_terms(row).travel_support == "conditional"
    assert "not guaranteed" in row.financial_summary and "差旅补助" in financial_summary_zh(row)
    assert fee_note(row, financial_terms(row), row.fee_evidence) == student_prices(row)
    assert not student_prices(replace(row, fee_eur=500))
    assert not record(CALL, date(2027, 1, 4))[1]


def test_onsite_dates_control_duration_and_partner_rate_does_not_lower_the_ordinary_price():
    row, tier = record(PARTNERS)
    assert row.mode == "hybrid" and row.location == "VHI in Lakes" and row.duration_days == 5
    assert tier == "self-funded" and row.fee_eur == 450 and row.fee == "€450"
    assert "Lake College" in row.financial_summary and "River Institute" in financial_summary_zh(row)
    assert "差旅和住宿自理" in financial_summary_zh(row)
    terms = financial_terms(row)
    assert terms.travel_support == terms.accommodation == "not_covered"
    assert terms.meals == "lunch_included"
    assert not student_prices(replace(row, fee_eur=25))
    assert not student_prices(replace(row, fee_evidence="Registration is free"))


@pytest.mark.parametrize("old,new", [
    ("May 31", "May 5"), ("January 3", "January 4"), ("January 6", "January 2"),
    ("Apply to USEO 2027", "Apply to USEO 2026"), ("University of Lakes", "University of Town"),
    ("<a href", "<a aria-disabled='true' href"), ("lab-example.", "lab-other."),
    ("#/", "#/redirect/"), ("No cost", "No cost for selected students only. No cost"),
    ("</main>", "Tuition €950</main>"), ("</main>", "This edition is online.</main>"),
])
def test_conflicting_lab_or_deadline_never_supplies_a_verified_campus(old, new):
    assert not labelled_call(school(CALL.replace(old, new))).get("mode")


@pytest.mark.parametrize("old,new", [
    ("at VHI in Lakes", "at VHI in Berlin"), ("€ 450.", "€ 450. Extra fee €500."),
    ("not included", "included"), ("online closing", "in-person closing"),
])
def test_inconsistent_waiver_or_venue_cannot_supply_the_full_package(old, new):
    assert not labelled_call(school(PARTNERS.replace(old, new))).get("fee_evidence")
