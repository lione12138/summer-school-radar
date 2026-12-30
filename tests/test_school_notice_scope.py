from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.date_extraction import _date_ranges
from research_school_radar.edition_links import visible_programme_html
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.localization import financial_summary_zh
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.registered_schedule import resolved_schedule, school_notice
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space

DAY = date(2026, 12, 29)
PROFILE = {"financial_access": {"approximate_currency_to_eur": {"EUR": 1, "USD": 0.95}}}


def _page(html, title="Summer School on Materials"):
    url = "https://example.edu/school"
    source = Source(title, url, "1", "continental Europe", "research_training_provider",
                    health_id="test-materials", programme_key="test-materials", follow_links=False)
    body = f"<title>{title}</title>{html}"
    return Page(url, title, clean_space(BeautifulSoup(body, "html.parser").get_text(" ")), body, source, DAY)


def _extract(page):
    with evaluation_date(DAY):
        row = extract_candidate(page, PROFILE)
        if row:
            for key in ("duration_evidence", "mode_evidence", "fee_evidence", "deadline_evidence"):
                assert getattr(row, key) in page.text
            return apply_hard_filters(row, PROFILE)


NOTICE = """<section><ul>
<li><a href="/admissions">Admissions</a></li><li><a href="/about">About</a></li>
<li><a href="/degree">Doctoral Program in Chemistry</a></li><li><a href="/labs">Labs</a></li>
</ul></section>
<section><h2>Summer School on Materials</h2><p>Time: February 18 - 26, 2027</p>
<p>Course Focus: Materials science and polymers</p>
<p>Fee: 500 USD</p><p>Application Deadline: December 31, 2026</p></section>"""


def test_degree_menu_outside_a_dated_notice_does_not_establish_attendance():
    row = _extract(_page(NOTICE))
    assert row.deadline == date(2026, 12, 31) and row.duration_days == 9
    assert row.mode == "uncertain" and not public_tier(row)
    assert row.fee_eur == 475 and row.summary == "Course Focus: Materials science and polymers"


@pytest.mark.parametrize(("old", "new"), [
    ("<ul>", "Apply to a doctoral program.<ul>"),
    ("<h2>", "<p>Apply for PhD admission</p><h2>"),
    ("<h2>", '<a href="/degree">Doctoral Program in Chemistry</a><h2>'),
    ("<p>Time:", "<p hidden>Time:"),
    ("500 USD", "500 USD Additional Fee: 300 USD"),
])
def test_duplicate_or_incomplete_notice_does_not_hide_recruitment(old, new):
    assert not _extract(_page(NOTICE.replace(old, new)))


DISCOUNT = """<h1>Summer School on Materials</h1>
Period: 14 -21 July 2027 Application Deadline: 14 June 2027
Tuition f ees: 500€ IMPORTANT NOTICE: Bachelor’s (last year), Master’s and PhD students
benefit from a special 50% discount. For them the tuition fees amount to 250€.
PhD students enrolled in doctoral programs of the Department of Chemistry
and supervised by tutors of the Department of Chemistry are exempt from the payment of the tuition fees.
Lessons will be held in Milan, at Science Hall. The program will be activated also in distance learning mode."""


def test_student_discount_and_departmental_waiver_cannot_replace_the_regular_price():
    row = _extract(_page(DISCOUNT))
    assert row.fee_eur == 500 and "250€" in row.fee_evidence and "are exempt" in row.fee_evidence
    assert row.mode == "hybrid" and row.location == "Milan"
    assert public_tier(row) == "self-funded" and not row.funding_available
    assert "Standard €500" in row.financial_summary and "students €250" in row.financial_summary
    assert "常规学费 €500" in financial_summary_zh(row) and "导师条件" in financial_summary_zh(row)
    assert "€250" not in financial_summary_zh(replace(row, fee_evidence="500€"))


@pytest.mark.parametrize("body", [
    DISCOUNT + " Apply for a doctoral program in chemistry.",
    DISCOUNT + " Additional tuition fees: 700€.",
    DISCOUNT.replace("Department of Chemistry", "Department of Chemistry PhD Admissions"),
    DISCOUNT.replace("250€", "200€"),
    DISCOUNT.replace("Lessons will be held", "Lessons might be held"),
])
def test_inconsistent_discounts_and_degree_offers_are_blocked(body):
    assert not _extract(_page(body))


BLENDED = """<ul><li><a href="/offers">Scholarship Offers</a></li></ul>
<h1>CALL FOR APPLICATIONS: Coastal Summer School on Climate | Erasmus+ | 4 ECTS - DEADLINE 13.01.2027</h1>
This school is organised by Port University of Technology (PUT) in cooperation with other partners
as part of an Erasmus+ Blended Intensive Programme.
Programme structure: Online preparation: 31 August – 2 September 2027
On-site Summer School in Port: 6–10 September 2027
Online consultations and project finalisation: 13–17 September 2027
Total workload: 120 hours, including lectures, site visits and online mentoring.
Registration form: <a href="https://example.edu/apply">https://example.edu/apply</a>"""


def test_online_preparation_and_finalisation_are_not_residential_or_selectable_weeks():
    row = _extract(_page(BLENDED))
    assert row.mode == "hybrid" and row.location == "Port"
    assert row.start_date == date(2027, 9, 6) and row.end_date == date(2027, 9, 10)
    assert row.duration_days == 5 and not row.sessions
    assert "Online preparation" in row.duration_evidence and "Online consultations" in row.mode_evidence
    assert row.deadline == date(2027, 1, 13) and row.application_link == "https://example.edu/apply"
    assert not row.funding_available and not row.funding_evidence and public_tier(row) == "unresolved"


@pytest.mark.parametrize("body", [
    BLENDED.replace("On-site", "Optional on-site"),
    BLENDED.replace("site visits", "optional site visits"),
    BLENDED.replace("13–17 September", "8–17 September"),
    BLENDED.replace("13.01.2027", "01.09.2027"),
    BLENDED.replace("On-site Summer School in Port", "On-site Summer School in Milan"),
    BLENDED.replace('href="https://example.edu/apply"', 'href="http://example.edu"'),
    BLENDED.replace("Programme structure:", "<p hidden>Programme structure:</p>"),
    BLENDED + " Summer school fees: 5000 EUR",
    BLENDED + " Applications closed.",
    BLENDED + " Optional session 1: 20–22 September 2027",
])
def test_ambiguous_online_and_on_site_events_remain_unresolved(body):
    assert not resolved_schedule(_page(body))


def test_unregistered_or_stale_notices_cannot_recover():
    for body in (BLENDED, NOTICE, DISCOUNT):
        page = _page(body)
        assert not _extract(replace(page, stale_if_error=True))
        assert not _extract(replace(page, source=replace(page.source, follow_links=True)))


RESIDENTIAL = """<h1>Winter School 2028</h1>
<h2>Winter School 2028: River Ecology</h2>
<p>Universität Linden, 6–10 March 2028</p>
<p>Join our intensive winter school at the University of Linden for research on freshwater habitats.</p>
<p>Who should apply?</p>
<p>The winter school is open to Master's and PhD students from all disciplines.</p>
<p>Before the winter school, all participants take part in an online preparatory session on field methods.</p>
<p>The participation fee is <b>€ 120</b>, which includes lunch and one dinner. Accommodation is not included.</p>
<p>Travel Stipends</p>
<p>Two travel stipends of up to €1,200 are available for participants from low-income countries.</p>
<p>Applications open on November 1st, 2027 and close on January 18th, 2028.</p>
<p>Leave your email to be notified when applications open: <a href="https://alerts.example.edu/">Alerts</a></p>"""


def _announcement(body=RESIDENTIAL, day=date(2027, 12, 7)):
    with evaluation_date(day):
        row = extract_candidate(_page(body, "Winter School 2028"), PROFILE)
        if row:
            row = apply_hard_filters(row, PROFILE)
            return row, public_tier(row)
        return None, ""


def test_undated_preparation_does_not_extend_a_single_campus_period():
    row, tier = _announcement()
    assert row.title == "Winter School 2028: River Ecology" and row.location == "Linden"
    assert row.start_date == date(2028, 3, 6) and row.end_date == date(2028, 3, 10)
    assert row.mode == "hybrid" and row.duration_days == 5 and not row.sessions
    assert "Linden" in row.duration_evidence and "online preparatory" in row.mode_evidence
    assert row.application_opens == date(2027, 11, 1) and row.deadline == date(2028, 1, 18)
    assert row.application_link == row.source_url and "PhD students" in row.eligibility
    assert row.fee_eur == 120 and "Accommodation is not included" in row.fee_evidence
    assert "€1,200" in row.funding_scope and "low-income countries" in row.funding_evidence
    assert tier == "competitive"
    terms = financial_terms(row)
    assert (terms.travel_support, terms.accommodation, terms.meals) == ("conditional", "not_covered", "lunch_included")
    for key in ("deadline", "opening", "funding", "mode", "duration", "fee"):
        quote = getattr(row, key + "_evidence")
        assert quote and quote in _page(RESIDENTIAL).text
    for day, status in [(date(2027, 10, 31), "not_open"), (date(2028, 1, 19), "closed")]:
        row, tier = _announcement(day=day)
        assert row.deadline_status == status and not tier


def test_participant_fee_must_match_the_quote_and_does_not_imply_a_travel_grant():
    body = RESIDENTIAL.partition("<p>Travel Stipends")[0] + "<p>Application deadline: 16 January 2028.</p>"
    row, tier = _announcement(body)
    assert tier == "low-fee" and not row.funding_available
    assert financial_terms(row).travel_support == "unknown"
    for edited in (replace(row, fee_eur=210), replace(row, fee="€ 210"),
                   replace(row, fee_evidence=row.fee_evidence.replace("includes lunch", "excludes lunch"))):
        assert financial_terms(edited).meals == financial_terms(edited).accommodation == "unknown"


@pytest.mark.parametrize(("old", "new"), [
    ("Universität Linden", "Universität Cedar"),
    ("Universität Linden", "Contact address, Linden"),
    ("<p>Universität", "<p hidden>Universität"),
    ("<p>Applications", "<p hidden>Applications"),
    ("all participants", "some participants"),
    ("Before the winter school", "During the winter school"),
    ("field methods.", "field methods. The main programme takes place online."),
    ("field methods.", "field methods. The campus visit is optional."),
    ("field methods.", "field methods. Lectures are delivered via Zoom."),
    ("field methods.", "field methods. Applications closed."),
    ("field methods.", "field methods. Application deadline: 1 January 2028."),
    ("January 18th", "March 18th"),
    ("November 1st, 2027", "February 1st, 2028"),
    ("<p>Applications", "<p>Travel grant applications"),
    ("€ 120", "€ 120 per day"),
    ("€ 120", "€ 120. Extra fee: €500"),
    ("are available", "are not available"),
    ("<p>Two travel", "<p hidden>Two travel"),
])
def test_conflicting_preparation_or_participant_terms_keep_the_school_unpublished(old, new):
    assert not _announcement(RESIDENTIAL.replace(old, new))[1]


PORTAL = """<header><h1 class="visually-hidden">Institute Application</h1></header>
<main><h1>Mineral Analysis Course</h1><dl>
<div><dt>Type of application</dt><dd>Mineral Analysis Course</dd></div>
<div><dt>Link to the application form</dt>
<dd><a href="https://example.edu/forms/mineral-analysis-course">Apply here</a></dd></div>
<div><dt>Description</dt><dd>From 4 to 15 June 2027, the Mineral Laboratory will offer a hands-on training course
in the analysis of field samples. The course is designed for graduate students in geology.
The course includes 20 hours of laboratory practicals and a field trip.
The course is organised as a collaboration between the Mineral Laboratory (University of Bath) and West Institute.
The course fee includes fieldwork and accommodation for 13 days. The fee is £1,100 (including accommodation).
Student accommodation will be provided at the College Hostel, next to the Mineral Laboratory building.
Travel to and from Bath and health insurance are the sole responsibility of the course participant.
A limited number of bursaries will be available to reduce fees only for students who show financial need
in their application.</dd></div>
<div><dt>Opening date</dt><dd>December 1st, 2026</dd></div>
<div><dt>Deadline</dt><dd>Friday 5 February 2027</dd></div></dl></main>"""


def _portal(body):
    page = _page(body, "Mineral Analysis Course · Institute Application")
    profile = {"financial_access": {"approximate_currency_to_eur": {"GBP": 1.20}}}
    with evaluation_date(DAY):
        if row := extract_candidate(page, profile):
            row = apply_hard_filters(row, profile)
            return row, public_tier(row)
        return None, ""


def test_portal_title_and_form_match_the_residential_course_and_its_validated_rate():
    row, tier = _portal(PORTAL)
    assert row.title == "Mineral Analysis Course" and row.location == "Bath"
    assert row.organizer == "Mineral Laboratory (University of Bath) and West Institute"
    assert row.application_link == "https://example.edu/forms/mineral-analysis-course"
    assert row.mode == "in-person" and row.duration_days == 12
    assert row.application_opens == date(2026, 12, 1) and row.deadline == date(2027, 2, 5)
    assert row.fee_eur == 1320 and "£1,100" in row.fee_evidence
    assert "health insurance" in row.fee_evidence and "financial need" in row.funding_scope
    assert tier == "competitive" and not row.fully_qualified
    terms = financial_terms(row)
    assert terms.accommodation == "included" and terms.travel_support == "not_covered"
    assert terms.meals == "unknown" and terms.support_status == "conditional"
    assert financial_terms(replace(row, fee="£80")).accommodation == "unknown"
    assert financial_terms(replace(row, location="York")).travel_support == "unknown"


@pytest.mark.parametrize(("old", "new"), [
    ('class="visually-hidden"', ""), ("<h1>Mineral", "<h1>Other"),
    ("<dd>Mineral", "<dd>Alternative"), ("<dd>From", "<dd hidden>From"),
    ("<dd>Friday", "<dd hidden>Friday"), ("Friday 5", "Monday 5"),
    ("Friday 5 February 2027", "Wednesday 2 December 2026"),
    ("<a href", "<a disabled href"), ("https://example.edu", "https://example.net"),
    ("mineral-analysis-course", "different-course"), ("laboratory practicals", "discussions"),
    ("a field trip", "an optional field trip"), ("a field trip", "an online field trip"),
    ("Mineral Laboratory building", "another laboratory building"), ("from Bath", "from York"),
    ("£1,100", "£2,400"), ("£1,100", "£1,100 plus £400"),
    ("including accommodation", "excluding accommodation"), ("will be available", "are no longer available"),
    ("in their application.", "in their application. Applications closed."),
])
def test_portal_must_not_recover_unrelated_or_invalid_course_applications(old, new):
    assert not _portal(PORTAL.replace(old, new))[1]


def _profile(body, title):
    page = _page(body, title)
    soup = visible_programme_html(page)
    return school_notice(page, soup, clean_space(soup.get_text(" ")), _date_ranges(page.text)[0])


ACCESS = """<p>Applicants must be enrolled in a university or recently graduated.
Students from partner institutions can also apply. International places are limited.</p>
<p>For selection, priority is given to local students. Applicants from other institutions may apply.</p>"""
PANELS = """<h1>Summer Schools</h1><h2>Field Methods Summer School</h2>
<p>Course dates: 4–8 July 2027. Application deadline: 12 January 2027.</p>
<section title="Eligibility">""" + ACCESS + """<p>Course fee: €550.</p></section>
<section title="Who can apply?">""" + ACCESS + "</section>"


def test_eligibility_panel_preserves_all_exceptions_and_priority_before_fees():
    terms = _profile(PANELS, "Summer Schools")
    assert terms == {"eligibility": clean_space(BeautifulSoup(ACCESS, "html.parser").get_text(" "))}
    for body in (PANELS.replace("local students", "partner students", 1),
                 PANELS.replace('title="Eligibility"', 'title="Grant eligibility"'),
                 PANELS.replace("Course fee:", "Only PhD students can apply. Course fee:"),
                 PANELS.replace("For selection", "For scholarships")):
        assert not _profile(body, "Summer Schools")


APPLICATION_TITLE = "Application | Historical Methods Summer School"
APPLICATION = """<aside><h2>Historical Methods Summer School</h2>
<p>Annual 5-day summer school in Delft<br>Teaching methods to those studying archival records</p></aside>
<article><h1>Application</h1><p>Historical Methods Summer School will take place in the city of
Delft (Netherlands) from 4–8 July 2027. Apply via this online form.</p>
<p>Application deadline: 12 January 2027.</p></article>"""


def test_current_venue_requires_a_dated_statement_and_audience_must_agree_with_it():
    fields = _profile(APPLICATION, APPLICATION_TITLE)
    assert fields["location"] == "Delft (Netherlands)" and "4–8 July 2027" in fields["mode_evidence"]
    assert fields["eligibility"] == "Teaching methods to those studying archival records"
    for body in (APPLICATION.replace("5-day", "7-day"), APPLICATION.replace("in Delft", "in Oslo")):
        assert "eligibility" not in _profile(body, APPLICATION_TITLE)
    for body in (APPLICATION.replace("will take place", "was held"), APPLICATION + " Online participation only.",
                 APPLICATION.replace("Delft (Netherlands)", "a venue to be confirmed")):
        assert not _profile(body, APPLICATION_TITLE)
