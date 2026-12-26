from datetime import date

import pytest

from research_school_radar.discovery_content import prepare_discovery_page
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.parse import is_excluded_programme
from research_school_radar.run_date import evaluation_date


DAY = date(2026, 12, 26)


def parse(html):
    src = Source("Untrusted title", "https://example.edu/event", "discovery", "global", "search_result")
    p = prepare_discovery_page(Page(src.url, src.name, "", html, src, DAY))
    with evaluation_date(DAY):
        row = extract_candidate(p, {"financial_access": {"approximate_currency_to_eur": {"EUR": 1.0}}})
        return p, apply_hard_filters(row, {}) if row else None


AI_SCHOOL = """<title>Spring School of AI 2027</title><main><h1>ABOUT</h1><h2>Our aims</h2>
Our mission is to help students at all stages in artificial intelligence meet and share research.
Program Lectures and student projects.
Application deadline: January 31, 2027. Spring School of AI: April 13–18, 2027
When &amp; Where The Spring School 2027 will be held from April 13 (Tuesday) to April 18 (Sunday)
in Mountain Lodge (Alps, Austria). The registration fee is 500 Kč and is non-refundable.
Thanks to our sponsors, accommodation, meals, and transportation from Prague are provided at no additional cost.
</main>"""


def test_name_is_corroborated_by_dated_body_and_location_matches_both_days():
    page, row = parse(AI_SCHOOL)
    assert row.title == page.title == "Spring School of AI 2027"
    assert row.location == "Mountain Lodge (Alps, Austria)" and row.mode == "in-person"
    assert row.funding_evidence in page.text and "from Prague" in row.funding_evidence
    assert "500" in row.fee and row.fee_eur is None
    assert row.summary.startswith("Our mission")
    assert not row.discovery_verified
    assert parse(AI_SCHOOL.replace("to April 18", "to April 19"))[1].location != row.location


@pytest.mark.parametrize("changed", [
    AI_SCHOOL.replace("AI 2027</title>", "AI 2026</title>"),
    AI_SCHOOL.replace("AI 2027</title>", "Art 2027</title>"),
    AI_SCHOOL.replace("Program Lectures", "May 4–10, 2027. Program Lectures"),
    AI_SCHOOL.replace("Spring School of AI:", "Workshop:"),
])
def test_generic_heading_does_not_borrow_an_unrelated_title(changed):
    assert parse(changed)[0].title == "ABOUT"


def test_split_visible_deadline_digit_is_not_a_reliable_cutoff():
    html = """<h1>International Business Summer School 2027</h1>12–16 July 2027.
        Application deadline: 2<time datetime="2027-04-15">5 March 2027</time>"""
    assert parse(html)[1] is None


def test_application_form_submission_and_onsite_capacity_caption():
    html = """<h1>Pre-PhD Spring School 2027 on Batteries 7–13 March 2027 · Münster, Germany · 20 places</h1>
        Who we are looking for Master's students and graduates with a physics degree.
        What we offer Hotel accommodation (twin room) with breakfast for the whole week
        Three lunches during the programme Reimbursement of your travel costs (according to DAAD travel rates)
        No participation fee How to apply Please fill in our online application form (it takes about 15-20 minutes)
        and add the following files by 15 January 2027 : - Transcript of Records"""
    page, row = parse(html)
    assert row.title == "Pre-PhD Spring School 2027 on Batteries"
    assert row.location == "Münster, Germany" and row.duration_days == 7
    assert row.deadline == date(2027, 1, 15) and row.deadline_evidence in page.text
    assert "Master's students" in row.eligibility and "according to DAAD" in row.funding_evidence
    assert not row.failed_hard_conditions
    assert parse(html.replace("15 January", "15 April"))[1].deadline is None
    assert parse(html.replace("What we offer", "Fully online. What we offer"))[1].mode != "in-person"


def test_doctoral_progress_is_eligibility_and_conditional_tuition_does_not_cover_travel():
    html = """<h1>European Doctoral Summer School 2027</h1>
        Deadline: 4 January 2027 Dates : 13-18 June 2027 Location : Lund University, Sweden
        Target audience : Doctoral Researchers who have completed at least two years of their doctoral programme.
        When selected by the University of Lund, the tuition fee is paid by your doctoral school.
        Additional costs, such as travel and meals that are not included, are at your own expense."""
    page, row = parse(html)
    assert not is_excluded_programme(page.text)
    assert is_excluded_programme(page.text + " Apply for our doctoral programme.")
    assert is_excluded_programme("Apply for a doctoral programme in law")
    assert financial_terms(row).support_status == "conditional"
    assert financial_terms(row).travel_support == "not_covered"
    assert not row.failed_hard_conditions


def test_fee_payment_deadline_does_not_hide_the_price_and_hybrid_talk_is_separate():
    _, row = parse("""<h1>Research Summer School 2027</h1>July 9–17, 2027.
        Aim Upon completion of the summer school, students will be able to apply statistical research methods.
        Invitation to guest lecture in hybrid mode.
        March 31, 2027: application deadline. April 21, 2027: deadline for the tuition fee payment.
        The registration fees are €500, covering tuition costs and coffee breaks.
        Classes will be exclusively in person.""")
    assert row.mode == "in-person" and "exclusively" in row.mode_evidence
    assert row.fee_eur == 500 and row.summary.startswith("Upon completion")
