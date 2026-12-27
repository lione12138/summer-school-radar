from datetime import date

import pytest
from bs4 import BeautifulSoup

from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.registered_call import labelled_call
from research_school_radar.run_date import evaluation_date

DAY = date(2026, 12, 27)
TITLE = "Supporting Undergraduate Research Experiences (SURE) Program"
LAB = """
<p>The research center offers paid mentored 10-week full-time summer experiences
in cardiac research in our research laboratories.</p>
<p>Program Dates June 2 – August 6, 2027. Application deadline: February 1, 2027.</p>
<p>The experience will be held in person at the Medical College North Campus: 42 Water Street.</p>
<p>Finalists must attend a virtual interview.</p>
<h3>Program Benefits</h3><ul><li>Compensation of $6,000</li>
<li>Free housing provided for those outside of the metro area</li>
<li>Free airfare for those living more than four hours away</li>
<li>Option to attend the scientific meeting in November with registration fees covered free of charge.</li></ul>
<h3>Eligibility</h3><ul><li>Full-time undergraduate student at a U.S. college</li>
<li>Foreign nationals must hold a valid visa.</li></ul>
"""


def call(body=LAB, title=TITLE, *, domain="research.example.edu", registered=True, stale=False):
    url = f"https://{domain}/summer"
    source = Source("University Research Center", url, "1", "North America", "research_training_provider",
                    programme_key="student-research" if registered else "")
    html = f"<main><h1>{title}</h1>{body}</main>"
    text = " ".join(BeautifulSoup(html, "html.parser").get_text(" ").split())
    return Page(url, title + " | Research Center", text, html, source, DAY, stale_if_error=stale)


def test_supervised_lab_placement_does_not_apply_free_conference_registration_to_the_cohort():
    page = call()
    with evaluation_date(DAY):
        row = apply_hard_filters(extract_candidate(page, {}), {})
        assert row.type == "summer_research_programme"
        assert row.deadline == date(2027, 2, 1) and public_tier(row) == "funded"
        assert row.location == "Medical College North Campus"
        assert "in person" in row.mode_evidence and row.mode_evidence in page.text
        assert not row.fee and not row.fee_evidence and row.fee_eur is None
        assert row.eligibility.endswith("valid visa.") and row.eligibility in page.text
        assert row.funding_evidence in page.text and row.funding_evidence.startswith("Compensation of $6,000")
        assert "four hours away" in row.funding_evidence and "meeting" not in row.funding_evidence


@pytest.mark.parametrize("obstacle", [
    "High school students may apply.", "This is a company internship.", "Remote participation.",
    "Semester placements.", "This summer placement was cancelled.", "The previous cohort is shown below.",
    "A second application deadline: March 1, 2027.", "Additional dates: July 3 - July 12, 2027.",
    "<div hidden>Application deadline: April 1, 2027.</div>",
])
def test_employment_school_calendar_and_ambiguous_evidence_do_not_confirm_a_cohort(obstacle):
    assert not labelled_call(call(LAB + obstacle)).get("registered_cohort")


def test_requires_mandatory_mentored_work_and_a_registered_academic_page():
    for page in (call(stale=True), call(registered=False), call(domain="company.example"),
                 call(LAB.replace("mentored", "optional")),
                 call(LAB.replace("Program Dates", "Registration dates")),
                 call(LAB.replace("February 1", "September 1"))):
        assert not labelled_call(page).get("registered_cohort")


def test_optional_trip_cannot_mask_an_explicit_fee_or_turn_unsupported_stipends_into_guarantees():
    assert "fee" not in labelled_call(call(LAB + "The course fee is EUR 700."))
    for warning in ("This year is unpaid.", "Benefits are subject to funding.", "No stipend is offered."):
        assert not labelled_call(call(LAB + warning)).get("funding_available")


def test_visiting_and_local_students_keep_both_stipend_conditions():
    title = "Summer Undergraduate Research Internships"
    body = """
    Summer Undergraduate Research Internship program runs from June 2 – August 6, 2027.
    Undergraduates come to research energy topics with faculty members.
    In addition to participating in academic research, interns learn about energy.
    LAB is a 10-week in-person program, offering a $6,500 stipend for visiting students and housing.
    For local students, the program offers a $7,500 stipend that does not include housing.
    <h3>Internship Requirements</h3><p>All requirements below must be met:</p>
    <ul><li>Have a 3.25 GPA</li><li>Be a U.S. citizen or permanent resident</li></ul>
    Application deadline: February 22, 2027.
    """
    page = call(body, title)
    row = extract_candidate(page, {}, as_of=DAY)
    assert row.deadline == date(2027, 2, 22)
    assert "permanent resident" in row.eligibility
    assert "$6,500" in row.funding_scope and "$7,500" in row.funding_scope
    assert row.funding_scope in page.text and row.funding_scope.endswith("does not include housing.")
    prior = body.replace("participating in academic research", "reading about previous research projects")
    assert not labelled_call(call(prior, title)).get("registered_cohort")


def test_research_match_and_required_lab_work_do_not_establish_a_physical_venue():
    body = """
    Summer Program Dates: June 1 - August 4, 2027. Application Deadline: February 18, 2027.
    Students will be matched with funded university researchers.
    Participants will engage in cancer research with an ongoing project, learn new laboratory techniques.
    At the conclusion of the summer program, students will present their summer work.
    <h3>Eligibility</h3><ul><li>Only current undergraduate students from the three partner universities.</li></ul>
    """
    with evaluation_date(DAY):
        row = apply_hard_filters(extract_candidate(call(body, "Cancer Research Internship"), {}), {})
        assert "partner universities" in row.eligibility
        assert "in-person status is uncertain" in row.failed_hard_conditions
        assert not public_tier(row)


def test_fellowship_faq_uses_the_dated_name_and_the_answer_for_attendance():
    name = "Medical Student Summer Fellowship Program FAQs"
    body = """
    HRI 2027 Medical Student Summer Research Fellowship. University Institute.
    Application deadline: January 29, 2027.
    The program will run from June 14, 2027 until August 6, 2027.
    <h2>Are students required to be onsite?</h2>
    <p>The summer program includes mandatory lectures at our main campus in NYC
    (12 West Street, New York, NY 10065). Because hands-on research experience is a core requirement,
    students will have an assigned desk onsite for the duration of the summer.
    Daily schedules will be determined by the research department in which each student is placed.</p>
    """
    page = call(body, name, domain="institute.example.org")
    row = extract_candidate(page, {}, as_of=DAY)
    assert row.title == "HRI 2027 Medical Student Summer Research Fellowship"
    assert row.location == "New York, NY"
    assert "mandatory lectures" in row.mode_evidence and row.mode_evidence in page.text
    assert row.summary.startswith("The summer program")
    assert not labelled_call(call(body.replace("2027 Medical", "2026 Medical"), name)).get("title")


def test_acronym_on_an_institute_site_requires_a_named_host_and_a_faculty_project():
    host = "River City Research Institute"
    body = f"""
    RISE provides undergraduate students with a paid summer research opportunity to study rivers
    under the mentorship of experienced researchers at {host}. RISE is sponsored by {host}.
    The Summer 2027 program will run from June 14 through August 13, 2027.
    Full-time, in-person. Students will be matched with a faculty mentor at the institute.
    They will work directly with their mentor to complete a research project.
    Students will receive a $7,500 stipend.
    <p>See the <a href="https://river.example.org/summer/application-guidelines/">Application Guidelines</a>.</p>
    Applications for Summer 2027 will be open from November 23, 2026, through January 8, 2027.
    """

    def example(text):
        page = call(text, "RISE Program", domain="river.example.org")
        page.title = f"RISE Program, {host}"
        return page

    with evaluation_date(DAY):
        page = example(body)
        row = apply_hard_filters(extract_candidate(page, {}), {})
        assert row.title == "RISE Program" and row.organizer == host
        assert row.eligibility in page.text and "undergraduate students" in row.eligibility
        assert row.application_link == page.url + "/application-guidelines/"
        assert row.deadline == date(2027, 1, 8) and row.start_date == date(2027, 6, 14)
        assert public_tier(row) == "funded"
    for wrong in (body.replace("faculty mentor", "teaching assistant"),
                  body.replace("sponsored by", "partnered with"), body + " High school students may apply."):
        assert not labelled_call(example(wrong)).get("registered_cohort")
    for bad in ("https://other.example.org", "https://[bad"):
        assert not labelled_call(example(body.replace("https://river.example.org", bad))).get("application_link")
