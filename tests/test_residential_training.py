from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.localization import financial_summary_zh
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.record_audit import deterministic_record_issues
from research_school_radar.registered_call import labelled_call
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space

DAY = date(2027, 1, 6)
PROFILE = {"financial_access": {"approximate_currency_to_eur": {"USD": 0.95, "GBP": 1.2, "EUR": 1}}}
INSTITUTE = """<title>2027 Summer Research Institute - Water Institute</title>
<p>2027 Summer Research Institute</p><h1>River Ecology</h1>
<p>June 6 – 11, 2027 | Lake Institute, Vermont</p>
<a href="/apply/">Learn more and apply</a>
<p>Application deadline for 2027 SRI is January 28, 2027.</p>
<p>The 2027 Water Summer Research Institute invites researchers to study groundwater and ecology.</p>
<p>Participants will explore the rivers in our region.</p>
<p>Applicants must apply to one of two categories of participants: Early : students. Senior : faculty.</p>
<strong>Registration Fees</strong>
<p>The fee covers all program fees, room and board. Participants pay for their travel.</p>
<p>$500 for Early Participants $800 for Senior Participants</p>
<p>Scholarship funding is available to people who might otherwise be unable to attend.
Scholarship awards will be made available to help with registration and travel costs.
Applicants may apply for one or both.</p>
<p>Venue : The Lake Institute, Vermont</p>
<p>The 2027 Summer Research Institute will be held at the Lake Institute in Vermont.</p>"""
FIELD = """<title>Wetlands Lab — River Group</title><h1>Wetlands Lab</h1>
Application deadline: March 13, 2027 <a href="/apply">Apply Here!</a>
This field research experience takes place at Oak Grove, a research station.
With scientific mentorship each participant will develop an independent research project.
Program Dates: July 7 – 19, 2027 Program Cost: $2,100 USD
The program fee is $2,100 USD. This covers meals and housing.
A limited number of scholarships may be awarded to students in need.
Scholarships can cover part of the program fee but do not include travel."""
COURSE = """<title>Coast 2027 - Biology Association</title><h1>Coastal Field Course: 2027</h1>
Course Dates: 6 July – 5 August 2027 Location: Forest Park, Ghana
Application Deadline: Applications will close on 4 February 2027
Our students perform field exercises and independent research projects.
Duration : 27 days on site Price : £750
The course fee is £750. This covers room and board.
All successful local applicants can apply for a regional scholarship.
Other applicants may apply for a limited number of full scholarships. These can cover tuition.
<a href="/apply/">Apply Now</a>"""


def page(html=INSTITUTE, name="Water Summer Research Institute"):
    url = "https://example.org/research/"
    source = Source(name, url, "1", "North America", "research_training_provider",
                    programme_key="water-training", health_id="water-training", follow_links=False)
    doc = BeautifulSoup(html, "html.parser")
    return Page(url, doc.title.get_text(), clean_space(doc.get_text(" ")), html, source, DAY)


def candidate(root):
    row, = extract_with_programme_evidence([root], PROFILE)
    return apply_hard_filters(row, PROFILE)


def test_residential_institute_keeps_both_rates_and_conditional_scholarships():
    root = page()
    with evaluation_date(DAY):
        row = candidate(root)
        assert row.title == "2027 Summer Research Institute: River Ecology"
        assert row.organizer == "Water Institute" and row.location == "Lake Institute, Vermont"
        assert row.application_link == "https://example.org/apply/"
        assert row.duration_days == 6 and row.deadline == date(2027, 1, 28)
        assert row.fee_eur == 760 and row.fee_evidence in root.text
        assert [(x.amount, x.conditions) for x in financial_terms(row).fee_options] == [
            (500, "for Early Participants"), (800, "for Senior Participants")]
        assert row.funding_evidence in root.text and "may apply" in row.funding_evidence
        assert public_tier(row) == "competitive"
        assert not deterministic_record_issues(row)


def test_fee_groups_stay_distinct_in_chinese():
    html = INSTITUTE.replace("Early", "Emerging").replace("Senior", "Established")
    with evaluation_date(DAY):
        summary = financial_summary_zh(candidate(page(html)))
        assert "学生及职业早期参与者 USD 500" in summary and "资深参与者 USD 800" in summary
        assert "不保证获得" in summary


def test_competitive_field_award_does_not_bypass_price_or_calendar_checks():
    with evaluation_date(DAY):
        lab = candidate(page(FIELD, "River Group Wetlands Lab"))
        assert lab.fee_eur == 1995 and lab.duration_days == 13
        assert financial_terms(lab).support_status == "conditional"
        assert not public_tier(lab)
        course = candidate(page(COURSE, "Biology Association Coastal Field Course"))
        assert course.fee_eur == 900 and course.location == "Forest Park, Ghana"
        assert "27 days on site" in course.source_conflicts[0]
        assert not public_tier(course)


@pytest.mark.parametrize(("old", "new"), [
    ("<h1>", "<h1 hidden>"),
    ("Lake Institute, Vermont</p>\n<a", "Other Institute, Vermont</p>\n<a"),
    ("January 28, 2027", "July 28, 2027"),
    ("$800", "£800"),
    ("may apply", "will receive aid"),
    ('href="/apply/"', 'href="javascript:void(0)"'),
    ("Participants will", "Attendees can participate online. Participants will"),
    ("Registration Fees", "Application deadline: March 21, 2027. Registration Fees"),
    ("Registration Fees", "Applications closed. Registration Fees"),
    ("Registration Fees", "July 2 – 15, 2027. Registration Fees"),
])
def test_ambiguous_training_does_not_supply_a_registered_call(old, new):
    assert old in INSTITUTE
    assert not labelled_call(page(INSTITUTE.replace(old, new))).get("programme_confirmed")


def test_stale_and_unregistered_training_cannot_be_recovered():
    root = page()
    assert not labelled_call(replace(root, stale_if_error=True))
    assert not labelled_call(replace(root, source=replace(root.source, follow_links=True))).get("programme_confirmed")


def scheduled_course():
    days = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")
    calendar = "".join(f"<details><summary>Day {i} – {day}, {11+i} July 2027</summary>"
                       "<table>Time Session Location Lab tutorial</table></details>"
                       for i, day in enumerate(days, 1))
    return f"""<title>Coastal mapping – Course Office</title>ABC Course <h1>Coastal mapping</h1>
    Practical course for doctoral students.
    <details><summary>Day 0 (Onboarding) -Tuesday, 6 July, 2027</summary>Course onboarding Online</details>
    {calendar}
    <table>Academia €530 PhD Student €530 Industry €900</table>
    Limited financial assistance is provided by the ABC Foundation in the form of
    registration fee waivers, travel grants and childcare grants.
    Twin rooms have been reserved for 6 nights from Sunday 11 July 2027 to Saturday 17 July 2027 at the City hotel.
    Please contact the hotel directly to make a booking with a code by the deadline of 18 June 2027.
    Date: 12 - 16 Jul 2027 Location: ABC Lisbon Venue: ABC Centre Deadline(s): Application: 8 Apr 2027
    <a href="https://example.org/register">Apply now</a>"""


def test_numbered_teaching_days_exclude_hotel_and_online_orientation():
    root = page(scheduled_course(), "ABC Coastal Mapping")
    with evaluation_date(DAY):
        row = candidate(root)
        assert row.mode == "hybrid" and "Course onboarding Online" in row.mode_evidence
        assert row.start_date == date(2027, 7, 12) and row.duration_days == 5
        assert row.deadline == date(2027, 4, 8) and row.deadline_evidence in root.text
        assert row.fee_eur == 530 and "Industry €900" in row.fee_evidence
        assert "儿童看护补助" in financial_summary_zh(row)
        assert public_tier(row) == "competitive"


@pytest.mark.parametrize(("old", "new"), [
    ("Day 4", "Day 6"), ("Thursday", "Friday"), ("14 July", "15 July"),
    ("6 July, 2027", "20 July, 2027"), ("Lab tutorial", "online lesson"),
    ("Lab tutorial", "Grants are withdrawn"),
    ("contact the hotel", "contact the admissions office"),
    ("Lab tutorial", "Online"), ("PhD Student €530", "PhD Student €700"),
    ("Apply now", "Currently closed"),
])
def test_competing_or_unverified_schedules_are_not_resolved(old, new):
    html = scheduled_course().replace(old, new)
    assert not labelled_call(page(html, "ABC Coastal Mapping")).get("labelled_period")
