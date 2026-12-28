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
