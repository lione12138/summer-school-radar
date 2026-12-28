"""Registered laboratory calls need a coherent calendar, application and supervision."""
from dataclasses import replace
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.research_intake import research_intake
from research_school_radar.run_date import evaluation_date
from research_school_radar.stipend_terms import stipend_terms
from research_school_radar.utils import clean_space, load_yaml


TODAY = date(2026, 12, 29)
PROFILE = load_yaml(Path("config/profile.yaml"))
ROOT = "https://training.example.edu/undergraduate/"
ACTION = '<a href="https://admissions.example.edu/">Apply Now</a>'
DATES = """<ul><li>Program Start Date: May 23, 2027</li><li>Program End Date: July 30, 2027</li>
<li>Program Length: 10 weeks</li><li>Application Deadline: March 1, 2027</li></ul>"""
OFFER = "On-campus housing provided, $6,500 stipend for ten weeks of REU"
CALL = f"""<h1>Engineering Scholars</h1>
SCHOLARS is a summer research experience for undergraduate students majoring in engineering.
The program matches participants with faculty mentors from across Example University
to study campus energy use. Participants will be trained to conduct team-based research
through participation in collaborative projects within the department.
{DATES}<h2>Additional Information:</h2><p>{OFFER}</p>{ACTION}"""


def _page(body, name="Engineering Summer Research Program", title="Engineering Scholars"):
    source = Source("Example University " + name, ROOT, "1", "North America", "research_training_provider",
                    health_id="campus-summer", programme_key="campus-summer", follow_links=False)
    title = title + " | Example University"
    html = f"<title>{title}</title><main>{body}</main>"
    return Page(ROOT, title, clean_space(BeautifulSoup(html, "html.parser").get_text(" ")), html, source, TODAY)


def _record(page):
    with evaluation_date(TODAY):
        row, = extract_with_programme_evidence([page], PROFILE)
        row = apply_hard_filters(row, PROFILE)
        for label in ("duration_evidence", "deadline_evidence", "mode_evidence", "funding_evidence", "opening_evidence"):
            quote = getattr(row, label)
            if quote:
                assert quote in page.text and row.evidence_sources[label] == ROOT
        return row, public_tier(row)


def test_supervised_placement_with_matching_payment_and_calendar():
    row, tier = _record(_page(CALL))
    assert tier == "funded" and row.type == "summer_research_programme"
    assert row.deadline == date(2027, 3, 1) and row.duration_days == 69
    assert row.location == row.organizer == "Example University"
    assert row.application_link == "https://admissions.example.edu/"
    assert "majoring in engineering" in row.eligibility
    assert row.funding_evidence == OFFER and row.fee_eur is None
    terms = financial_terms(row)
    assert (terms.accommodation, terms.meals, terms.travel_support) == ("covered", "unknown", "unknown")
    assert "$6,500" in stipend_terms(row).en and "校内住宿" in stipend_terms(row).zh
    assert not stipend_terms(replace(row, duration_days=50))


@pytest.mark.parametrize("body", [
    CALL.replace("10 weeks", "8 weeks"), CALL.replace("ten weeks", "nine weeks"),
    CALL.replace("Program Start", "Application Start"), CALL.replace("March 1", "October 15"),
    CALL.replace("Application Deadline", "Funding Application Deadline"),
    CALL.replace("faculty mentors", "employers"), CALL.replace("Additional Information:", "Past benefits:"),
    CALL.replace(OFFER, OFFER + " only if selected"), CALL.replace(OFFER, "No " + OFFER),
    CALL.replace("<p>", "<p hidden>"), CALL.replace("https:", "javascript:"),
    CALL.replace("Apply Now", "Learn more"), CALL.replace("<a ", '<a aria-disabled="true" '),
    CALL + '<a href="https://other.example.edu/">Apply Now</a>', CALL + " Applications are closed.",
    CALL + " Other fees: USD 300.", CALL + " Study remotely.", CALL + " Housing is not guaranteed.",
    CALL + " Applications are due February 5, 2027.", CALL + " Student session May 15–25, 2027.",
])
def test_ambiguous_student_intakes_do_not_create_an_award(body):
    assert not research_intake(_page(body))


def test_expected_pay_and_possible_housing_do_not_confirm_support_or_attendance():
    note = ("The lab expects to offer paid summer research positions. "
            "On-campus housing and housing funding are not guaranteed.")
    row, tier = _record(_page(CALL.replace(OFFER, note)))
    assert not tier and row.mode == "uncertain" and not row.location
    assert row.funding_available is None and not row.funding_type and row.funding_evidence == note
    assert financial_terms(row).accommodation == "unknown"


def test_paid_residence_requires_one_list_and_consistent_deadlines():
    body = f"""<h1>TEST Summer Scholars</h1>
    A residential summer research program for Example undergraduate students.
    <h3>Program benefits</h3><ul><li>Eight weeks of mentored, full-time research in an Example
    research lab (May 30 - July 23, 2027)</li><li>On-campus housing (paid by program)
    and $3100 summer stipend</li></ul>
    The program is open to all current first-year Example students interested in research.
    Summer 2027 applications are due March 1. Applications are due March 1, 2027. {ACTION}"""
    page = _page(body, "TEST Summer Scholars")
    row, tier = _record(page)
    assert tier == "funded" and "first-year" in row.eligibility
    assert "$3100" in stipend_terms(row).zh and row.mode == "in-person"
    assert not research_intake(_page(body.replace("due March 1.", "due April 1."), "TEST Summer Scholars"))
    assert not research_intake(_page(body.replace("stipend</li>", "stipend if selected</li>"), "TEST Summer Scholars"))
    assert not research_intake(_page(body.replace("</li><li>", "</li></ul><ul><li>"), "TEST Summer Scholars"))
    assert not research_intake(replace(page, stale_if_error=True))
    assert not research_intake(replace(page, source=replace(page.source, layer="discovery")))


def test_required_campus_stay_checks_both_dates_and_opening():
    body = f"""Undergraduate Summer Research
    Spend your summer doing research at Example University June 1-August 5, 2027
    This program is open to students from other universities.
    From June 1 through August 5, you'll stay in Auburn, Maine, and work in a research lab alongside faculty.
    <ul><li>When: 10 weeks during the summer (June 1-August 5)</li>
    <li>Application Opens: October 1, 2026</li><li>Application Deadline: January 4, 2027</li></ul>
    {ACTION.replace("admissions.example.edu", "forms.example.org")}"""
    row, tier = _record(_page(body))
    assert tier == "unresolved" and row.mode == "in-person" and row.application_link == ROOT
    assert row.application_opens == date(2026, 10, 1) and row.location == "Auburn, Maine"
    assert not row.funding_available
    assert not research_intake(_page(body.replace("through August 5", "through August 9")))
    assert not research_intake(_page(body.replace("October 1, 2026", "February 1, 2027")))


_ETAP = "https://etap.nsf.gov/award/123/opportunity/45"
_COMPONENTS = f"""<h1>Summer Research in Applied Engineering</h1>
<p>Students conduct interdisciplinary research at Example University for a 10-week period.
The summer program hosts summer research students in the laboratories of ABC affiliated faculty.</p>
<h2>Program Components</h2>
<ul><li>The program for 2027 will run Monday, May 31 - Friday, August 6</li>
<li>The program provides financial support of $5550 for the 10-week period.
In addition, it will cover travel expenses and provide a food allowance and free room and board
on Example University’s campus.</li>
<li>Students will be matched with ABC affiliated faculty advisors based on research interests.</li></ul>
<h2>Applications open November 2, 2026 - February 1, 2027</h2>
<h3>Eligibility</h3><p>You must have health insurance and attend an undergraduate institution.</p>
<h3>How to Apply</h3><p>Apply via the NSF ETAP portal : <a href="{_ETAP}">{_ETAP}</a></p>"""
_ENDPOINTS = """<h1>Undergraduate Research Program</h1>
<a href="/application">Apply Now</a><h2>Summer 2027 Research Program</h2>
<p>Program Starts: May 24, 2027 | Ends: July 30, 2027</p>
<p>We are currently accepting applications for Summer 2027 Research Program.</p>
<h2>Program Overview</h2><ul>
<li>University of Lakes offers a 10-week summer undergraduate research program.</li>
<li>Students perform independent research under the supervision of faculty members.</li>
<li>Participants receive instruction in laboratory safety and first-hand use of specialized laboratory instrumentation.</li>
</ul><h2>Eligibility</h2><ul>
<li>Undergraduates currently attending any US university are eligible.</li>
<li>Competitive stipends are provided to participants plus room and board in a University dormitory.</li>
</ul><h2>Application</h2><ul><li>Application deadline is Jan. 15.</li></ul>
<a href="/application">Apply for the undergraduate research program</a>"""


def _calendar(html):
    if "Program Starts" in html:
        page = _page(html, name="Undergraduate Research Program", title="Undergraduate Research Program")
        page.source.name = "University of Lakes Undergraduate Research Program"
        return page
    return _page(html, name="Summer Research in Applied Engineering", title="Summer Research in Applied Engineering")


def test_component_list_separates_application_window_and_supervised_residence():
    row, tier = _record(_calendar(_COMPONENTS))
    assert tier == "funded" and row.duration_days == 68
    assert row.start_date == date(2027, 5, 31) and row.end_date == date(2027, 8, 6)
    assert row.application_opens == date(2026, 11, 2) and row.deadline == date(2027, 2, 1)
    assert row.application_link == _ETAP and row.location == "Example University"
    assert "health insurance" in row.eligibility
    assert "$5550" in row.financial_summary and "校内食宿" in stipend_terms(row).zh
    assert not stipend_terms(replace(row, duration_days=60))


def test_named_summer_call_can_locate_a_short_deadline_before_both_full_dates():
    row, tier = _record(_calendar(_ENDPOINTS))
    assert tier == "competitive" and row.duration_days == 68
    assert row.application_link == "https://training.example.edu/application"
    assert row.deadline == date(2027, 1, 15) and row.start_date == date(2027, 5, 24)
    assert row.eligibility.endswith("are eligible.") and "竞争性" in stipend_terms(row).zh
    assert financial_terms(row).accommodation == "conditional"
    with evaluation_date(date(2027, 1, 16)):
        assert not public_tier(apply_hard_filters(row, PROFILE))


@pytest.mark.parametrize("body,old,new", [
    (_COMPONENTS, "Monday", "Tuesday"), (_COMPONENTS, "Friday", "Wednesday"),
    (_COMPONENTS, "August 6", "April 6"), (_COMPONENTS, "November 2, 2026", "March 2, 2027"),
    (_COMPONENTS, "February 1, 2027", "February 1, 2026"),
    (_COMPONENTS, "Example University’s", "Other University’s"),
    (_COMPONENTS, "10-week period.", "9-week period."),
    (_COMPONENTS, "will be matched", "might be matched"),
    (_COMPONENTS, "hosts summer research", "no longer hosts summer research"),
    (_COMPONENTS, "<a href", "<a disabled href"), (_COMPONENTS, _ETAP, "https://elsewhere.example.edu/apply"),
    (_COMPONENTS, "The program provides", "The program may provide"),
    (_COMPONENTS, "You must", "This program is remote. You must"),
    (_COMPONENTS, "</ul>", "</ul>Apply by February 25, 2027."),
    (_COMPONENTS, "Eligibility", "Eligibility and housing fees"),
    (_ENDPOINTS, "Jan. 15.", "August 2."), (_ENDPOINTS, "Jan. 15.", "early February."),
    (_ENDPOINTS, "accepting applications", "considering applications"),
    (_ENDPOINTS, "July 30, 2027", "July 30, 2028"),
    (_ENDPOINTS, "first-hand use", "remote use"),
    (_ENDPOINTS, "Students perform", "Students may perform"),
    (_ENDPOINTS, "Competitive stipends", "Past competitive stipends"),
    (_ENDPOINTS, "Application deadline", "Priority application deadline"),
    (_ENDPOINTS, "Application deadline", "Application deadline is Jan. 18. Application deadline"),
    (_ENDPOINTS, "/application", "https://other.example.edu/application"),
    (_ENDPOINTS, "Program Overview", "Program Overview. Applications closed."),
    (_ENDPOINTS, "currently accepting", "not currently accepting"),
    (_ENDPOINTS, ">Application</h2>", ">Financial Aid Application</h2>"),
    (_ENDPOINTS, "/application", "/doctoral-application"),
    (_ENDPOINTS, 'href="/application">Apply Now', 'href="https://other.example.edu/">Apply Now'),
    (_ENDPOINTS, "a University dormitory", "a Stanford dormitory"),
    (_COMPONENTS, "Program Components", "Another Program Components"),
    (_COMPONENTS, "<h2>Applications open", "<h2>Secondary Graduate Program</h2><h2>Applications open"),
    (_COMPONENTS, "You must", "The application portal closes on January 8, 2027. You must"),
    (_COMPONENTS, "You must", "Recipients are responsible for all housing and travel costs. You must"),
    (_COMPONENTS, "You must", "We are not currently accepting applications. You must"),
])
def test_course_calendar_cannot_borrow_an_application_or_placement(body, old, new):
    assert old in body
    with evaluation_date(TODAY):
        assert research_intake(_calendar(body.replace(old, new))) is None
