"""Regression examples for university research calls with distinct host and application roles."""
from dataclasses import replace
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.research_intake import recover_intake, research_intake
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space, load_yaml

DAY = date(2026, 12, 28)
PROFILE = load_yaml(Path("config/profile.yaml"))
ROOT = "https://programs.example.edu/summer/"
NSF = "https://etap.nsf.gov/award/700/opportunity/910"
APPLY = f'<a href="{NSF}">Apply Now</a>'


def _page(body, title="Systems REU", *, notice=""):
    source = Source("Example University " + title, ROOT, "1", "North America", "research_training_provider",
                    health_id="systems-reu", programme_key="systems-reu", follow_links=False)
    html = f"<title>{title}</title>{notice}<main><h1>{title}</h1>{body}</main>"
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    return Page(ROOT, title, text, html, source, DAY)


def _record(page, day=DAY):
    with evaluation_date(day):
        skips = {}
        row, = extract_with_programme_evidence([page], PROFILE, skips)
        assert not skips
        row = apply_hard_filters(row, PROFILE)
        for field in ("duration_evidence", "opening_evidence", "deadline_evidence", "funding_evidence", "mode_evidence"):
            if quote := getattr(row, field):
                assert quote in page.text
                assert row.evidence_sources[field] == ROOT
        return row, public_tier(row)


HOST = f"""
Applications for Summer 2027 open December 4, 2026. {APPLY}
Research Experience for Undergraduates (REU) offered through National Engineering Center.
<p>Through hands-on research and faculty mentorship, students develop research skills and build networks.</p>
Spend Summer 2027 at the University of Lakes working alongside faculty and fellow undergraduate students.
Host Institution: University of Lakes, Bay City, Michigan Program Dates: May 23rd - July 23rd, 2027
Application Opens: December 4, 2026 Application Deadline: March 15, 2027
This is a funded summer research experience for undergraduates.
Selected participants receive: A summer research stipend of $6,000. On-campus housing for the duration of the program.
Meal support. Travel assistance of up to $600.
Who Should Apply? Four-year college and university students: Current undergraduates in science or engineering
who will remain enrolled through August. Must be a U.S. Citizen or Permanent Resident.
Prior research experience is not required. Build connections with peers, and industry professionals. {APPLY}"""


def test_host_institution_is_not_implied_by_the_source_or_a_navigation_event():
    notice = '<nav>Industry job fair March 8-10, 2027</nav><a>Degree Programs</a>'
    page = _page(HOST, notice=notice)
    row, tier = _record(page)
    assert row.organizer == "National Engineering Center"
    assert row.location == "University of Lakes, Bay City, Michigan"
    assert row.start_date == date(2027, 5, 23) and row.end_date == date(2027, 7, 23)
    assert row.deadline == date(2027, 3, 15) and row.application_link == NSF
    assert "Permanent Resident" in row.eligibility and "up to $600" in row.funding_evidence
    assert tier == "competitive"
    assert not _record(page, date(2026, 12, 3))[1]
    assert not _record(page, date(2027, 3, 16))[1]


@pytest.mark.parametrize("notice", [
    "Applications are now closed.", "The application is not live yet.", "Remote participation is possible.",
    "This program is virtual.", "Hybrid delivery.", "All places have been filled.", "Registration fee $900.",
    "Only some participants can receive the stipend.", "Housing is conditional.", "Funding is limited to seniors.",
    "Priority Deadline: January 5, 2027.", "Application deadline: January 8, 2027.", "Additional charge $400.",
    "Internship dates June 1 - July 10, 2027.", "Applications are no longer accepted.",
    "Participants will not receive funding.", "Only two students are eligible for support.",
    "Travel costs must be paid by students.", "An additional payment of USD 800 is required.",
    "Applications for the summer program have ended.", "Only students with prior funding can apply.",
    "Only grants for local students are provided.", "Applications are paused.",
    "Stipends are limited to two recipients.", "This programme is currently unavailable.",
])
def test_conflicts_outside_the_main_call_still_block_recovery(notice):
    assert research_intake(_page(HOST, notice=notice)) is None


@pytest.mark.parametrize(("old", "new"), [
    ("Host Institution: University of Lakes", "Host Institution: University of Streams"),
    ("December 4, 2026 Application", "December 8, 2026 Application"),
    ("Application Deadline:", "Mentor Application Deadline:"),
    ("Application Deadline:", "Scholarship Application Deadline:"),
    ("Summer 2027 at", "Summer 2026 at"),
    ("Selected participants receive:", "Selected participants might receive:"),
    ("research and faculty mentorship", "research and student connections"),
    ("March 15, 2027", "June 15, 2027"),
    ("industry professionals", "industry internships"),
    ("Permanent Resident", "temporary employee"),
    (NSF, "https://attacker.example.edu.invalid/apply"),
    (NSF, "https://etap.nsf.gov.evil.org/award/700/opportunity/910"),
    (NSF, "javascript:void(0)"),
])
def test_ambiguous_or_mismatched_call_cannot_be_used_to_complete_the_record(old, new):
    assert research_intake(_page(HOST.replace(old, new))) is None


def test_distinct_portals_and_stale_or_unregistered_sources():
    assert research_intake(_page(HOST + '<a href="https://www.example.edu/apply">Apply Here</a>')) is None
    page = _page(HOST)
    assert not research_intake(replace(page, stale_if_error=True))
    for change in (dict(health_id=""), dict(layer="discovery"), dict(follow_links=True),
                   dict(evidence_urls={"programme": ROOT + "dates"})):
        assert not research_intake(replace(page, source=replace(page.source, **change)))


SCIENCE = """
<div><p>The summer program brings emerging researchers together with scientists at the Observatory Center
to explore AI and astronomy.</p>
<section><h3>2027 Summer Program applications</h3>
Applications are due <time datetime="2027-02-01">February 1, 2027</time>.
Internship runs from <time datetime="2027-06-07">June 7, 2027</time>
through <time datetime="2027-08-13">August 13, 2027</time>.
Interns will be given a stipend for the summer. Housing and travel expenses will be covered.
<a href="https://academicjobsonline.org/ajo/jobs/312">Apply on AcademicJobsOnline</a></section>
<ul aria-label="Program location"><li>Star City, Ohio</li><li>Observatory Center</li></ul></div>
<p>Work alongside scientists applying AI to explore astronomy and the physical sciences.</p>
2025 Summer Program recap 80+ In-person workshop attendees."""


def test_location_label_belongs_to_the_current_application_section():
    page = _page(SCIENCE, "Space Summer Program")
    row, tier = _record(page)
    assert row.location == "Star City, Ohio" and row.organizer == "Observatory Center"
    assert row.mode_evidence == "Star City, Ohio Observatory Center" and "workshop" not in row.mode_evidence
    assert "Housing" in row.funding_evidence and tier == "funded"


@pytest.mark.parametrize(("old", "new"), [
    ("Program location", "Workshop location"), ("2027 Summer Program applications", "2025 Summer Program applications"),
    ("2027-06-07", "2027-06-08"), ("2027-02-01", "2027-03-01"),
    ("the Observatory Center", "the Science Center"), ("</section>", "</section></div><div>"),
    ("Work alongside", "Previously work alongside"), ("Housing and travel expenses", "Travel expenses"),
])
def test_historic_attendance_and_an_unrelated_location_are_never_sufficient(old, new):
    assert research_intake(_page(SCIENCE.replace(old, new), "Space Summer Program")) is None


def test_corresponding_two_application_ranges_dont_override_research_dates():
    body = f"""REU Summer 2027 Application Please submit your application between November 15, 2026 - January 22, 2027.
    {APPLY} Our summer research program offers undergraduate students the opportunity to work closely with LAB faculty
    mentors on solving a challenging question in fundamental research.
    Program dates: May 25 - July 30, 2027 (10 weeks) Location: University of Lakes, Bay City, MI
    Application deadline: Application will be open on November 15, 2026 and due on January 22, 2027.
    Compensation: Students receive a stipend of $7,000 for the summer.
    Additionally, students receive free housing, travel to/from the REU site, and other benefits.
    Eligibility: Must be U.S. Citizen or Permanent Resident, 18 years of age or older.
    Must be an undergraduate and have completed at least one year of studies by the start of the program.
    Applicants cannot be currently enrolled at the University of Lakes."""
    fields = research_intake(_page(body))[1]
    assert fields["application_opens"] == date(2026, 11, 15) and fields["deadline"] == date(2027, 1, 22)
    assert fields["start_date"] == date(2027, 5, 25) and "cannot be" in fields["eligibility"]
    assert not research_intake(_page(body.replace("due on January 22", "due on January 23")))


def test_edition_label_supplies_year_only_for_its_own_period():
    body = f"""{APPLY} The application portal opens on November 9, 2026 and the application deadline
    for our REU program is on February 1, 2027. The department at the University of Lakes offers a research
    experience program where undergraduate students work closely with a faculty mentor and their research group
    on an individual project. Participants will receive a $7,000 stipend and University housing is provided.
    Travel costs to and from Bay City are also covered.
    Eligibility Requirements: Applications for the REU program are sought from current undergraduate students
    who are citizens or permanent residents. Applicants should not have earned a degree as of the start of the REU program.
    The 2027 summer program will run from May 27 – July 31 . The application deadline is February 1, 2027."""
    fields = research_intake(_page(body))[1]
    assert fields["end_date"] == date(2027, 7, 31) and fields["location"] == "Bay City"
    assert not research_intake(_page(body.replace("The 2027 summer", "The summer")))
    assert not research_intake(_page(body.replace("The 2027 summer", "The 2026 summer")))
    assert not research_intake(_page(body + " Location: New York"))


def test_recovery_never_overrides_existing_dates_costs_or_a_different_call():
    page = _page(HOST)
    row, _ = _record(page)
    partial = replace(row, start_date=None, end_date=None, duration_days=None, duration_evidence="",
                      mode="uncertain", application_link=page.url)
    assert recover_intake(page, [], partial)
    assert recover_intake(page, [], row) is None
    for fields in (
        dict(deadline=date(2027, 3, 16)), dict(application_opens=date(2026, 9, 30)),
        dict(application_link=page.url + "another"), dict(fee_eur=0), dict(fee="€200"),
        dict(deadline_status="closed"), dict(source_conflicts=["Another edition"]),
        dict(funding_available=False), dict(funding_evidence="Participants will receive a $7,000 award."),
        dict(funding_scope="Restricted to partner universities."), dict(duration_days=28),
        dict(mode="online"), dict(flexible_research_dates=True),
    ):
        assert recover_intake(page, [], replace(partial, **fields)) is None
    for reason in ("multiple_periods", "workshop_title", "multiple_programmes", "missing_title"):
        assert recover_intake(page, [reason], None) is None


def test_outreach_is_not_recruitment_but_does_not_prove_in_person_delivery():
    body = f"""This 10-week summer research experience offers a Michigan community college student
    hands-on training in data science. Working with the Alpine Lab, the participant will develop an independent
    project in environmental data science. The participant will help lead hands-on activities for high school
    students, such as data analysis. Program Start Date: May 23, 2027 Program End Date: July 30, 2027
    Application Deadline: February 15, 2027 {APPLY} Summer Undergraduate Research Fellowship"""
    fields = research_intake(_page(body))[1]
    assert fields["attendance_unconfirmed"] and "mode" not in fields and "funding_available" not in fields
    assert not research_intake(_page(body + " We also admit high school students."))


def test_email_submission_stays_on_the_official_page_instead_of_the_university_admissions_site():
    body = """Research and Extension Experience for Undergraduates.
    This program is open only to students currently enrolled in U.S. colleges and universities.
    Email your application to <a href="mailto:lab@example.edu">lab@example.edu</a> by February 15, 2027.
    The 2027 program will run from June 1 to July 23, 2027 at Alpine State University in Bay City, Michigan.
    Participants receive: A $5,800 stipend Lodging and meals Reimbursement for travel to and from Alpine State University
    After being accepted into the program, you will be matched with a faculty mentor whose research aligns with your interests.
    <a href="https://admissions.example.edu/apply/">Apply Now</a>"""
    page = _page(body, "Ecosystems REEU")
    row, tier = _record(page)
    assert row.application_link == ROOT and row.organizer == "Alpine State University"
    assert row.location == "Bay City, Michigan" and row.deadline == date(2027, 2, 15)
    assert "open only" in row.eligibility and tier == "funded"
    assert not research_intake(_page(body.replace("lab@example.edu", "lab@other.edu")))
    assert not research_intake(_page(body.replace("mailto:lab@", "mailto:other@")))
