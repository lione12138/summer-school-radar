"""Registered REU calls must resolve campus terms separately from other affiliations."""
from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import extract_candidate
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.registered_call import labelled_call
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 30)
LINK = "https://etap.nsf.gov/award/123/opportunity/456"
TITLE = "Lake Astronomy Summer REU Program"
PAY = f"""
LKU is hosting a fully-funded 8-week summer REU from June 6, 2027 – July 31, 2027 during which undergraduates
work with faculty. Undergraduate researchers will return to LKU in January to present their research at
the National Astronomy Meeting (NAM).
Funding Participating undergraduate researchers will receive a total stipend of $5,500:
$5,000 will be paid in two monthly installments at the end of June ($2500)
and the end of July ($2500), and the remaining $500 after attending NAM.
During the 8-week summer session, all travel to and from LKU will be covered,
on-campus housing will be provided, and undergraduates will also receive a $115/week meal allowance.
<a href="{LINK}">Click here to Apply through NSF ETAP System</a>
All applications completed by January 25, 2027 will be given full consideration.
Application Deadline Monday, January 25th, 2027
Our mentor is a fellow at the University of Somewhere, Ohio.
"""
SITE = f"""
Our Summer 2027 Application Opens December 1 and Closes February 1.
<a href="{LINK}">LKU Astronomy REU – NSF Education and Training Application</a>
About Our Program Lake Kent University (LKU) in Stanford, California, has been a
Research Experiences for Undergraduates site since 1980.
Our program is in person and runs from early June through early August.
Students will be enrolled at Lake Kent University and will earn credit.
The total stipend is $6000, and each student will be eligible to receive up to $500 in travel expense reimbursement.
Housing is included with the program, and room choices are based on availability at the LKU dorms (i.e. single or shared rooms).
Program Dates June 1, 2027 to August 3, 2027 Astronomy REU Locations LKU research projects are offered at
several locations across Stanford, California. Application Closes on February 1, 2027.
"""


def _page(body):
    source = Source("Lake Kent University REU", "https://astro.lku.edu/reu/", "1", "North America",
                    "research_training_provider", programme_key="lake-reu", health_id="lake", follow_links=False)
    html = f"<h1>{TITLE}</h1>Students work on a summer research project at the university. {body}"
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    return Page(source.url, TITLE, text, html, source, DAY)


def test_stipend_balance_requires_attendance_and_host_must_not_be_mentor_affiliation():
    page = _page(PAY)
    terms = labelled_call(page)
    assert terms["application_link"] == LINK
    assert terms["organizer"] == terms["location"] == "LKU"
    assert terms["mode"] == "in-person" and terms["mode_evidence"] in page.text
    assert terms["funding_evidence"] in page.text
    assert "$500 after attending NAM" in terms["funding_evidence"]
    assert "$115/week meal allowance" in terms["funding_evidence"]


def test_eligible_travel_reimbursement_does_not_make_a_guaranteed_award_conditional():
    page = _page(SITE)
    row = extract_candidate(page, {}, as_of=DAY)
    assert row.application_link == LINK and row.organizer == "Lake Kent University"
    assert row.location == "Stanford, California" and row.funding_evidence in page.text
    terms = financial_terms(row)
    assert (terms.support_status, terms.accommodation, terms.travel_support) == ("offered", "covered", "conditional")
    assert financial_terms(replace(row, funding_scope="All awards are competitive.")).support_status == "conditional"
    assert financial_terms(replace(row, funding_evidence="Limited grants. " + row.funding_evidence)).support_status == "conditional"
    assert financial_terms(replace(row, application_link=page.url)).support_status == "conditional"


@pytest.mark.parametrize("html", [
    PAY.replace("5,500", "8,500"), PAY.replace("attending NAM", "attending NMA"),
    PAY.replace("5,500", "5,5,00"), PAY.replace("end of June", "end of May"),
    PAY.replace("LKU is hosting", "ABC is hosting"), PAY.replace("8-week", "7-week"),
    PAY.replace("January 25,", "January 26,"), PAY + " Remote work is the only option.",
    SITE.replace("across Stanford", "across Dallas"), SITE.replace("Summer 2027", "Summer 2026"),
    SITE.replace("will be enrolled at Lake", "will be enrolled at Hill"), SITE.replace("LKU dorms", "ABC dorms"),
    SITE.replace("Closes February 1", "Closes February 4"), SITE.replace("<a href", "<a disabled href"),
    SITE + f'<a href="{LINK}1">Alternative</a>', SITE + " Stipends are competitive.",
    SITE.replace("in person", "remote"), SITE.replace("https:", "http:"),
])
def test_ambiguous_awards_never_supply_verified_application_or_attendance(html):
    terms = labelled_call(_page(html))
    assert "application_link" not in terms and "mode" not in terms
