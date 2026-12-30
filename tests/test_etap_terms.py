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


RESIDENCE = f"""
For 10 weeks these students will participate in research about stars and galaxies in small groups.
Projects range from simulation to instrument design. The application portal is live!
Program Dates: June 7 - August 13, 2027
Housing is provided to the students free of charge in a dormitory room nearby the LKU.
Travel from the student's university or home city to Kent is also provided.
The stipend for the summer is $6500 with an additional meal allowance.
The student must be available for the entire 10 weeks of the program.
Virtual internship options can be arranged if the student is unable to travel to Kent due to family reasons.
Application Portal Opens: December 22, 2026 Application Deadline: February 1, 2027 at 11:59 PM EST.
<ul><li>Must be 18 years of age on the first day (June 7, 2027).</li>
<li>Must be a US citizen, US national, or US permanent resident.</li>
<li>Must be an undergraduate enrolled at a university until the end of the REU program (August 13, 2027).</li>
<li>Students enrolled in combined bachelor's/master's degree programs are still eligible.
Students enrolled in master's degree programs at non-US colleges and universities will be considered on a case-by-case basis.</li>
<li>Must not be enrolled at Example University.</li></ul>
<p>You can apply for the program via NSF's ETAP site <a href="{LINK}">here</a>.</p>
"""


def test_enrolment_exception_preserves_full_restrictions_and_conditional_virtual_option():
    page = _page(RESIDENCE)
    row = extract_candidate(page, {}, as_of=DAY)
    assert row and row.application_link == LINK and row.location == "Kent"
    assert row.target_level == "undergraduate" and "11:59 PM EST" in row.deadline_evidence
    assert row.mode == "hybrid" and "unable to travel" in row.mode_evidence
    assert "case-by-case" in row.eligibility and "Must not be enrolled at Example" in row.eligibility
    assert row.eligibility in page.text and row.deadline == date(2027, 2, 1)
    assert financial_terms(row).travel_support == "offered"
    assert financial_terms(row).accommodation == "covered"
    assert row.fee_eur is None and "$6500" in row.funding_evidence


@pytest.mark.parametrize("body", [
    RESIDENCE + " Apply for our degree programs.",
    RESIDENCE + " Fully online.",
    RESIDENCE + " Only selected participants receive financial support.",
    RESIDENCE + " Students pay for their own housing.",
    RESIDENCE.replace("Application Deadline:", "Housing Application Deadline:"),
    RESIDENCE.replace("You can apply", "Do not apply"),
    RESIDENCE + " Application Deadline: March 2, 2027.",
    RESIDENCE.replace("10 weeks of", "8 weeks of"),
    RESIDENCE.replace("US permanent resident", "local resident"),
    RESIDENCE.replace("to Kent due", "to Oxford due"),
    RESIDENCE.replace("August 13, 2027)", "August 14, 2027)"),
    RESIDENCE.replace("<a href", "<a aria-disabled='true' href"),
    RESIDENCE.replace("https://etap.nsf.gov/", "https://example.org/"),
])
def test_enrolment_exception_does_not_hide_other_recruitment_or_conflicts(body):
    assert extract_candidate(_page(body), {}, as_of=DAY) is None
